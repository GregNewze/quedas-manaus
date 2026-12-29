"""Etapa PADRONIZADO: transforma os três formatos da ANEEL numa tabela só, validada.

Entrada:  data/bruto/aneel/interrupcoes/*.parquet (2017–2026)
Saída:    data/padronizado/interrupcoes_<escopo>.parquet
          data/padronizado/relatorio_<escopo>.json   (o que entrou, saiu e por quê)

Passos, para cada ano:
  1. lê o arquivo no formato dele e renomeia para o esquema único;
  2. remove duplicatas exatas (todas as colunas do arquivo); PARA se passar de 1%,
     exceto nos anos com erro já documentado (ver DUPLICATAS_CONHECIDAS);
  3. aplica o recorte do escopo (pipeline/escopos.py).
Depois, no conjunto todo:
  4. padroniza o nome do alimentador (3 estilos → "SIGLA-NN");
  5. liga cada alimentador à região (conjunto) da divisão atual, vigente desde 2025;
  6. traduz a causa para categorias (pipeline/referencias/causas_regras.csv);
  7. marca linhas suspeitas (sem apagar).

Uso: python pipeline/padronizar.py --escopo manaus
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from escopos import ESCOPOS  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
BRUTO = RAIZ / "data" / "bruto" / "aneel" / "interrupcoes"
SAIDA = RAIZ / "data" / "padronizado"
REF = Path(__file__).resolve().parent / "referencias"
ANOS = range(2017, 2027)

LIMITE_DUPLICATAS = 0.01
# Anos em que a duplicação é um erro já investigado e documentado; neles a trava vira aviso.
# Cada ano conhecido tem a taxa esperada: se o arquivo for republicado com outra taxa, a trava volta a parar.
TAXA_ESPERADA = {2025: 0.50, 2020: 0.0716}
TOLERANCIA_TAXA = 0.01
DUPLICATAS_CONHECIDAS = {
    2025: "evidencias/2025-arquivo-duplicado (arquivo publicado em dobro; só a versão sem duplicatas bate com o DEC oficial)",
    2020: "7,2% de linhas repetidas no Amazonas; confirmado erro: sem duplicatas, 14/14 conjuntos batem com o DEC oficial, como publicado 0/14 (validar_dec.py)",
}

# Motivo de expurgo do formato 2026 (texto) → código do formato antigo (dicionário até dez/2025)
EXPURGO_TEXTO = {
    "nao houve expurgo": 0,
    "falha nas instalacoes da unidade consumidora": 1,
    "obras de interesse exclusivo": 2,
    "situacao de emergencia": 3,
    "inadimplemento": 4,
    "racionamento": 5,
    "dia critico": 6,
    "alivio de carga": 7,
    "origem externa": 8,
}

COLUNAS = [
    "ano_arquivo", "formato", "distribuidora", "conjunto_cod", "conjunto_nome", "municipio_ibge",
    "alimentador_bruto", "subestacao_bruta", "ordem", "programada", "expurgo_cod", "inicio", "fim",
    "consumidores_afetados", "consumidores_conjunto", "nivel_tensao", "causa_bruta",
]


def sem_acento(x: str | None) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    return unicodedata.normalize("NFKD", str(x)).encode("ascii", "ignore").decode().upper().strip()


def sql_formato(ano: int, arquivo: str, filtro: str) -> str:
    """SELECT que leva o arquivo de um ano ao esquema único (sem deduplicar)."""
    if ano <= 2025:
        return f"""
        select {ano} ano_arquivo, '{'A' if ano < 2025 else 'A2025'}' formato,
               trim(SigAgente) distribuidora,
               IdeConjuntoUnidadeConsumidora conjunto_cod, DscConjuntoUnidadeConsumidora conjunto_nome,
               null::bigint municipio_ibge,
               DscAlimentadorSubestacao alimentador_bruto, DscSubestacaoDistribuicao subestacao_bruta,
               cast(NumOrdemInterrupcao as varchar) ordem,
               DscTipoInterrupcao = 'Programada' programada,
               IdeMotivoInterrupcao expurgo_cod,
               DatInicioInterrupcao inicio, DatFimInterrupcao fim,
               NumUnidadeConsumidora consumidores_afetados, NumConsumidorConjunto consumidores_conjunto,
               NumNivelTensao nivel_tensao, DscFatoGeradorInterrupcao causa_bruta
        from (select distinct * from '{arquivo}' where {filtro.format(dist='NomAgenteRegulado', conj='IdeConjuntoUnidadeConsumidora')})
        """
    return f"""
        select {ano} ano_arquivo, 'B' formato, trim(SigAgente) distribuidora,
               CodConjUnidadeConsumidora conjunto_cod, DscConjuntoUnidadeConsumidora conjunto_nome,
               CodMunicipioIBGE municipio_ibge,
               CodAlimentador alimentador_bruto, cast(CodSubestacao as varchar) subestacao_bruta,
               cast(CodInterrupcao as varchar) ordem,
               DscFatoGeradorTipo = 'Programada' programada,
               DscMotivoExpurgo expurgo_texto,
               DatInicioInterrupcao inicio, DatFimInterrupcao fim,
               QtdConsumidoresAfetados consumidores_afetados, QtdConsumidoresAtivos consumidores_conjunto,
               NumNivelTensao nivel_tensao,
               concat_ws(' / ', DscFatoGeradorOrigem, DscFatoGeradorTipo, DscFatoGeradorCausa, DscFatoGeradorDetalhe) causa_bruta
        from (select distinct * from '{arquivo}' where {filtro.format(dist='NomAgente', conj='CodConjUnidadeConsumidora')})
        """


def ler_ano(con: duckdb.DuckDBPyConnection, ano: int, escopo: dict, rel: dict) -> pd.DataFrame:
    arquivo = (BRUTO / f"interrupcoes-energia-eletrica-{ano}.parquet").as_posix()
    filtro = f"{{dist}} ilike '{escopo['distribuidora_like']}'"
    if escopo["conjuntos"]:
        filtro += f" and {{conj}} in {tuple(escopo['conjuntos'])}"
    dist_col = "NomAgenteRegulado" if ano <= 2025 else "NomAgente"

    # duplicatas medidas na distribuidora inteira (é um defeito do arquivo, não do recorte)
    total, distintas = con.sql(f"""
        select count(*), (select count(*) from (select distinct * from '{arquivo}'
                          where {dist_col} ilike '{escopo['distribuidora_like']}'))
        from '{arquivo}' where {dist_col} ilike '{escopo['distribuidora_like']}'""").fetchall()[0]
    taxa = 1 - distintas / total if total else 0.0
    info = {"linhas_distribuidora": total, "distintas_distribuidora": distintas, "taxa_duplicatas": round(taxa, 4)}
    if taxa > LIMITE_DUPLICATAS:
        if ano not in DUPLICATAS_CONHECIDAS:
            raise SystemExit(f"PARADO: {ano} tem {taxa:.1%} de linhas duplicadas (limite {LIMITE_DUPLICATAS:.0%}). "
                             "Investigar antes de seguir e, se for erro do arquivo, registrar em DUPLICATAS_CONHECIDAS.")
        if abs(taxa - TAXA_ESPERADA[ano]) > TOLERANCIA_TAXA:
            raise SystemExit(f"PARADO: {ano} tem {taxa:.1%} de duplicadas, mas o erro documentado era "
                             f"{TAXA_ESPERADA[ano]:.1%}. O arquivo mudou: investigar de novo.")
        info["aviso"] = DUPLICATAS_CONHECIDAS[ano]

    df = con.sql(sql_formato(ano, arquivo, filtro)).df()
    if "expurgo_texto" in df:
        def cod(t):
            t = sem_acento(t).lower()
            return next((v for k, v in EXPURGO_TEXTO.items() if k in t), None)
        texto = df.pop("expurgo_texto")
        df["expurgo_cod"] = texto.map(cod)
        sem_mapa = texto[df.expurgo_cod.isna() & texto.notna()]
        if len(sem_mapa):  # texto novo de expurgo não pode virar "sem expurgo" calado
            novos, exemplos = len(sem_mapa), sem_mapa.unique()[:5].tolist()
            raise SystemExit(f"PARADO: {ano} tem {novos} motivos de expurgo sem mapeamento, ex.: {exemplos}. "
                             "Acrescentar em EXPURGO_TEXTO.")
    info["linhas_no_escopo"] = len(df)
    rel["anos"][str(ano)] = info
    print(f"{ano}: {total:,} linhas da distribuidora, {taxa:.1%} duplicadas; {len(df):,} no escopo", flush=True)
    return df[COLUNAS]


# ---------- alimentadores ----------

def carregar_subestacoes() -> dict[str, str]:
    with (REF / "subestacoes.csv").open(encoding="utf-8") as f:
        return {r["nome_antigo"]: r["sigla"] for r in csv.DictReader(f)}


RE_NOVO = re.compile(r"^A([A-Z]{2,3})DJ\d-0*(\d+)$")      # AJQDJ2-02  (2021+)
RE_CURTO = re.compile(r"^([A-Z]{2,3})-0*(\d+)$")           # JQ-02      (2026)
RE_PARENTESES = re.compile(r"\(\s*([A-Z]{2,3})-0*(\d+)\s*\)")  # "ALIMENTAR MÓVEL 01 ( MV-01)"


def nome_subestacao_antigo(s: str) -> str:
    s = sem_acento(s)
    s = re.sub(r"\(.*", "", s).replace("SUBESTACAO", "")
    s = re.sub(r"^SE\s+", "", s.strip()).replace("138KV", "").strip()
    return s


def padronizar_alimentador(bruto: str | None, subestacao: str | None, subs: dict[str, str]) -> str | None:
    a = sem_acento(bruto)
    if not a:
        return None
    for rx in (RE_NOVO, RE_CURTO, RE_PARENTESES):
        m = rx.search(a)
        if m:
            return f"{m.group(1)}-{int(m.group(2)):02d}"
    # estilo antigo "JARAQUI 02": sigla pela subestação + último número do nome
    sigla = subs.get(nome_subestacao_antigo(subestacao or ""))
    num = re.findall(r"(\d+)", a)
    if sigla and num and "AUX" not in a:
        return f"{sigla}-{int(num[-1]):02d}"
    return None


# ---------- causas ----------

def carregar_regras() -> list[tuple[re.Pattern, str, str]]:
    with (REF / "causas_regras.csv").open(encoding="utf-8") as f:
        linhas = sorted(csv.DictReader(f), key=lambda r: int(r["ordem"]))
    return [(re.compile(r["padrao"]), r["categoria"], r["sensivel_clima"]) for r in linhas]


def normalizar_causa(c: str | None) -> str:
    c = sem_acento(c)
    c = re.sub(r"\s*[;|]\s*|\s+-\s+|\s*/\s*", " / ", c)
    return re.sub(r"\s+", " ", c).strip()


def classificar(c: str, regras) -> tuple[str, str]:
    for rx, cat, clima in regras:
        if rx.search(c):
            return cat, clima
    return "sem_regra", "talvez"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--escopo", default="manaus", choices=sorted(ESCOPOS))
    args = ap.parse_args()
    escopo = ESCOPOS[args.escopo]
    SAIDA.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    rel: dict = {"escopo": args.escopo, "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "anos": {}}

    df = pd.concat([ler_ano(con, a, escopo, rel) for a in ANOS], ignore_index=True)

    # 4. alimentador
    subs = carregar_subestacoes()
    pares = df[["alimentador_bruto", "subestacao_bruta"]].drop_duplicates()
    pares["alimentador"] = [padronizar_alimentador(a, s, subs) for a, s in zip(pares.alimentador_bruto, pares.subestacao_bruta)]
    df = df.merge(pares, on=["alimentador_bruto", "subestacao_bruta"], how="left")

    # 5. região atual: conjunto da divisão nova (2025+) que concentra mais consumidor×hora de cada
    #    alimentador. A MESMA regra vale para todos os anos, para a série não quebrar na virada 2024→2025
    #    (o conjunto real da linha continua em conjunto_cod, que é o usado na validação do DEC).
    #    pureza = fração do consumidor×hora do alimentador que cai nessa região.
    nova = df[df.ano_arquivo >= 2025].dropna(subset=["alimentador"]).copy()
    nova["ch"] = (nova.fim - nova.inicio).dt.total_seconds().clip(lower=0) / 3600 * nova.consumidores_afetados.fillna(0)
    peso = nova.groupby(["alimentador", "conjunto_cod", "conjunto_nome"]).ch.sum().reset_index()
    # a ordem das linhas que o DuckDB devolve varia entre rodadas e muda a última casa das somas:
    # arredondar e desempatar pelo código deixa o mapa idêntico em toda rodada
    peso["ch"] = peso.ch.round(6)
    peso["pureza"] = (peso.ch / peso.groupby("alimentador").ch.transform("sum")).round(6)
    mapa = peso.sort_values(["ch", "conjunto_cod"], ascending=[False, True], kind="stable").drop_duplicates("alimentador")
    mapa = mapa.rename(columns={"conjunto_cod": "regiao_cod", "conjunto_nome": "regiao_nome", "pureza": "regiao_pureza"})
    mapa = mapa[["alimentador", "regiao_cod", "regiao_nome", "regiao_pureza"]]
    mapa.sort_values("alimentador").to_csv(SAIDA / f"mapa_alimentador_regiao_{args.escopo}.csv", index=False)
    df = df.merge(mapa, on="alimentador", how="left")

    # 6. causas
    regras = carregar_regras()
    causas = pd.DataFrame({"causa_bruta": df.causa_bruta.dropna().unique()})
    causas["causa_norm"] = causas.causa_bruta.map(normalizar_causa)
    cl = causas.causa_norm.map(lambda c: classificar(c, regras))
    causas["causa_categoria"] = [x[0] for x in cl]
    causas["sensivel_clima"] = [x[1] for x in cl]
    df = df.merge(causas, on="causa_bruta", how="left")
    df.loc[df.programada == True, ["causa_categoria", "sensivel_clima"]] = ["programada", "nao"]  # noqa: E712
    df["taxonomia"] = df.inicio.dt.year.map(lambda y: "componente" if y and y <= 2020 else "prodist")
    # a troca de taxonomia acontece ao longo de 2020–2021; o texto denuncia o estilo
    df.loc[df.causa_norm.str.contains("PROPRIAS DO SISTEMA|MEIO AMBIENTE|TERCEIROS", na=False), "taxonomia"] = "prodist"

    # 7. marcas (não apagam nada)
    df["duracao_h"] = (df.fim - df.inicio).dt.total_seconds() / 3600
    df["consumidor_hora"] = df.duracao_h.clip(lower=0) * df.consumidores_afetados
    df["fl_data_nula"] = df.inicio.isna() | df.fim.isna()
    df["fl_fim_antes_inicio"] = df.duracao_h < 0
    df["fl_duracao_72h"] = df.duracao_h > 72
    df["fl_afetados_maior_conjunto"] = df.consumidores_afetados > df.consumidores_conjunto
    df["fl_zero_afetados"] = df.consumidores_afetados <= 0  # 1.163 linhas em 2017–2019; não pesam no DEC
    df["fl_fora_do_ano"] = df.inicio.dt.year != df.ano_arquivo
    df["fl_sem_alimentador"] = df.alimentador.isna()
    df["fl_sem_regiao_atual"] = df.regiao_cod.isna()
    df["expurgado"] = df.expurgo_cod.fillna(0) != 0
    df["menor_3min"] = df.duracao_h < 0.05

    cols_fl = [c for c in df.columns if c.startswith("fl_")]
    rel["linhas_finais"] = len(df)
    rel["marcas"] = {c: int(df[c].sum()) for c in cols_fl}
    ch = df.consumidor_hora.sum()
    rel["cobertura"] = {
        "alimentador_padronizado_%linhas": round(100 * (1 - df.fl_sem_alimentador.mean()), 2),
        "regiao_atual_%consumidor_hora": round(100 * df.loc[~df.fl_sem_regiao_atual, "consumidor_hora"].sum() / ch, 2),
        "causa_com_regra_%linhas": round(100 * (df.causa_categoria != "sem_regra").mean(), 2),
    }
    rel["causas_sem_regra"] = (df[df.causa_categoria == "sem_regra"].causa_norm.value_counts().head(30).to_dict())
    rel["categorias"] = df.causa_categoria.value_counts().to_dict()

    arq = SAIDA / f"interrupcoes_{args.escopo}.parquet"
    df.to_parquet(arq, index=False)
    (SAIDA / f"relatorio_{args.escopo}.json").write_text(json.dumps(rel, indent=2, ensure_ascii=False, default=str), "utf-8")
    causas.sort_values("causa_bruta").to_csv(SAIDA / f"causas_classificadas_{args.escopo}.csv", index=False)  # para revisão humana
    print(json.dumps({k: rel[k] for k in ("linhas_finais", "marcas", "cobertura")}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

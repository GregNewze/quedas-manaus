"""Base por bairro: quantas vezes e por quanto tempo a luz cai em cada bairro de Manaus.

Fonte: tabela UCBT_tab da BDGD (um registro por unidade consumidora de baixa tensão), que traz o
DIC e o FIC de cada mês, os indicadores individuais que a ANEEL cobra da distribuidora.
Anos: BDGD 2024 (meses de 2024) e BDGD 2025 (meses de 2025).

Passos
1. Lê só Manaus (MUN 1302603) e só ligações ativas (SIT_ATIV = AT).
2. Bairro: o nome escrito pela distribuidora (BRR) é levado ao nome oficial (bairros_nomes.oficial).
   Quem fica sem bairro herda o bairro dos vizinhos de transformador, se ≥ 5 vizinhos têm bairro e
   ≥ 80% deles concordam (mesmo transformador = mesma rua). O resto fica de fora e é contado.
3. Chance de ficar sem luz num dia, por consumidor: 1 − exp(−FIC/dias) (quedas como eventos raros e
   independentes no período). A chance do bairro é a média dos consumidores.
4. Só sai bairro com ≥ MIN_CONSUMIDORES no ano: nenhuma linha individual é publicada.

Checagens gravadas no relatório (os testes cobram):
- média de FIC/DIC por conjunto dos consumidores ≈ FEC/DEC oficial do conjunto (padronizado/validacao);
- vizinhos: parcela dos consumidores cujo transformador tem a maioria no mesmo bairro;
- mapa: parcela dos consumidores cujo transformador cai no polígono do bairro (OSM) ou a ≤ 300 m dele.

Saídas: data/analitico/bairro_ano.parquet, bairro_mes.parquet, relatorio_bairros.json
    python pipeline/montar_bairros.py
"""
from __future__ import annotations

import calendar
import json
import zipfile
import sys
from pathlib import Path

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bairros_nomes import ZONA_RURAL, oficial  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
BDGD = RAIZ / "data" / "bruto" / "aneel" / "bdgd"
ANOS = range(2019, 2026)    # BDGD publicada pela ANEEL para a Amazonas Energia
# 2019 e 2020 vêm no modelo antigo (M10): DIC/FIC só do ano, sem os meses, e o transformador em UNI_TR_D.
# Todo ano é conferido com o DEC/FEC oficial; 2019–2022 não fecham e ficam de fora (relatorio_bairros.json).


def _gdb(ano: int) -> tuple[str, str]:
    z = f"Amazonas_Energia_7019_{ano}-12-31.zip"
    nomes = zipfile.ZipFile(BDGD / z).namelist()
    return z, sorted({n.split("/")[0] for n in nomes if n.split("/")[0].endswith(".gdb")})[0]


GDB = {a: _gdb(a) for a in ANOS if (BDGD / f"Amazonas_Energia_7019_{a}-12-31.zip").exists()}
OSM_BAIRROS = RAIZ / "data" / "bruto" / "osm" / "bairros_manaus.json"
REGIOES = RAIZ / "data" / "analitico" / "regiao_dia.parquet"
CONTINUIDADE = RAIZ / "data" / "bruto" / "aneel" / "continuidade" / "indicadores-continuidade-coletivos-20{d}0-20{d}9.parquet"
SAIDA = RAIZ / "data" / "analitico"
MANAUS_IBGE = "1302603"
MIN_CONSUMIDORES = 100
VIZ_MIN, VIZ_CONCORDA = 5, 0.80
DIVERGE = 0.75  # menos que isso dentro do polígono do bairro = endereço e mapa discordam
MESES = range(1, 13)
TOLERA_OFICIAL = 0.10   # ano só entra se a média das casas bate com o DEC e o FEC oficiais (±10%) em todo conjunto
# Ano reprovado ainda pode servir CALIBRADO (só para o perfil do bairro, nunca para o número publicado do ano):
# cada conjunto é multiplicado pelo fator oficial/média das casas. Precisa ser dado real (não um valor de
# preenchimento, como o FIC = 1 em todas as casas de 2019). Conjunto com fator fora de 0,5…2 sai; o ano só
# fica se sobrarem ≥ 80% das casas.
FATOR_CALIBRA = (0.5, 2.0)
CALIBRA_MIN_CASAS = 0.8
PREENCHIMENTO_MAX = 0.5  # se mais da metade das casas tem o mesmo FIC, é valor de preenchimento
COLS = ["UNI_TR_MT", "CONJ", "MUN", "BRR", "CLAS_SUB", "SIT_ATIV"] + [f"DIC_{m:02d}" for m in MESES] + [f"FIC_{m:02d}" for m in MESES]


def caminho(ano: int) -> str:
    z, g = GDB[ano]
    return "/vsizip/" + (BDGD / z).as_posix() + "/" + g


def mensal(ano: int) -> bool:
    return "DIC_01" in pyogrio.read_info(caminho(ano), layer="UCBT_tab")["fields"]


def ler_consumidores(ano: int) -> pd.DataFrame:
    if mensal(ano):
        d = pyogrio.read_dataframe(caminho(ano), layer="UCBT_tab", columns=COLS,
                                   where=f"MUN='{MANAUS_IBGE}'", read_geometry=False)
    else:   # modelo antigo: só o total do ano; fica em DIC_ANO/FIC_ANO e os meses ficam vazios
        d = pyogrio.read_dataframe(caminho(ano), layer="UCBT_tab",
                                   columns=["UNI_TR_D", "CONJ", "MUN", "BRR", "CLAS_SUB", "SIT_ATIV", "DIC", "FIC"],
                                   where=f"MUN='{MANAUS_IBGE}'", read_geometry=False)
        d = d.rename(columns={"UNI_TR_D": "UNI_TR_MT", "DIC": "DIC_ANO", "FIC": "FIC_ANO"})
    d = d[d.SIT_ATIV.str.strip() == "AT"].reset_index(drop=True)
    d["ano"] = ano
    d["CONJ"] = d["CONJ"].astype(int)
    for c in d.columns:
        if c.startswith(("DIC_", "FIC_")):
            d[c] = d[c].fillna(0.0).astype(float)
    return d


def atribuir_bairro(d: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    d = d.copy()
    d["bairro_nome"] = d.BRR.map(oficial)
    d["bairro_origem"] = np.where(d.bairro_nome.notna(), "nome", None)
    com = d[d.bairro_nome.notna()]
    cont = com.groupby(["UNI_TR_MT", "bairro_nome"]).size().rename("n").reset_index()
    tot = cont.groupby("UNI_TR_MT").n.transform("sum")
    cont["parcela"] = cont.n / tot
    cont["total"] = tot
    moda = (cont.sort_values(["UNI_TR_MT", "n", "bairro_nome"], ascending=[True, False, True], kind="stable")
                .drop_duplicates("UNI_TR_MT").set_index("UNI_TR_MT"))
    ok = moda[(moda.total >= VIZ_MIN) & (moda.parcela >= VIZ_CONCORDA)].bairro_nome
    falta = d.bairro_nome.isna()
    herdado = d.loc[falta, "UNI_TR_MT"].map(ok)
    d.loc[falta, "bairro_nome"] = herdado
    d.loc[falta & herdado.notna(), "bairro_origem"] = "vizinhos"
    # concordância com os vizinhos (só quem tem bairro pelo nome): o bairro dele é a maioria do transformador?
    nome = d[d.bairro_origem == "nome"]
    concorda = (nome.UNI_TR_MT.map(moda.bairro_nome) == nome.bairro_nome)
    por_bairro = concorda.groupby(nome.bairro_nome).mean()
    sem = d[d.bairro_nome.isna()]
    rel = {
        "consumidores": int(len(d)),
        "bairro_pelo_nome": int((d.bairro_origem == "nome").sum()),
        "bairro_pelos_vizinhos": int((d.bairro_origem == "vizinhos").sum()),
        "sem_bairro": int(len(sem)),
        "sem_bairro_nomes_mais_comuns": {k: int(v) for k, v in sem.BRR.fillna("<vazio>").value_counts().head(10).items()},
        "vizinhos_concordam_geral": round(float(concorda.mean()), 4),
        "vizinhos_concordam_pior_bairro": {k: round(float(v), 4) for k, v in por_bairro.nsmallest(5).items()},
    }
    return d, rel


def chance(fic: np.ndarray, dias: np.ndarray | int) -> np.ndarray:
    return 1.0 - np.exp(-fic / dias)


def agregar(d: pd.DataFrame, ano: int, regioes: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = d[d.bairro_nome.notna()].copy()
    dias_ano = 366 if calendar.isleap(ano) else 365
    tem_meses = "FIC_01" in d
    if tem_meses:
        d["fic_ano"] = d[[f"FIC_{m:02d}" for m in MESES]].to_numpy().sum(axis=1)
        d["dic_ano"] = d[[f"DIC_{m:02d}" for m in MESES]].to_numpy().sum(axis=1)
    else:
        d["fic_ano"], d["dic_ano"] = d.FIC_ANO.to_numpy(), d.DIC_ANO.to_numpy()
    d["chance"] = chance(d.fic_ano.to_numpy(), dias_ano)
    d["residencial"] = d.CLAS_SUB.fillna("").str.startswith("RE")
    g = d.groupby("bairro_nome")
    ano_tab = pd.DataFrame({
        "consumidores": g.size(),
        "fic_medio": g.fic_ano.mean(),
        "dic_medio": g.dic_ano.mean(),
        "chance_dia": g.chance.mean(),
        "chance_dia_p10": g.chance.quantile(0.10),
        "chance_dia_p90": g.chance.quantile(0.90),
        "parcela_sem_queda": g.fic_ano.apply(lambda s: (s == 0).mean()),
        "parcela_residencial": g.residencial.mean(),
        "parcela_pelos_vizinhos": g.bairro_origem.apply(lambda s: (s == "vizinhos").mean()),
    }).reset_index()
    # região (conjunto ANEEL) onde mora a maior parte do bairro; só na divisão vigente (2025+)
    reg = d.groupby(["bairro_nome", "CONJ"]).size().rename("n").reset_index()
    reg["parcela"] = reg.n / reg.groupby("bairro_nome").n.transform("sum")
    reg = reg.sort_values(["bairro_nome", "n", "CONJ"], ascending=[True, False, True], kind="stable").drop_duplicates("bairro_nome")
    ano_tab = ano_tab.merge(reg[["bairro_nome", "CONJ", "parcela"]].rename(
        columns={"CONJ": "conjunto_cod", "parcela": "parcela_conjunto"}), on="bairro_nome")
    ano_tab["regiao_nome"] = ano_tab.conjunto_cod.map(regioes)  # None em 2024 (divisão antiga)
    ano_tab.insert(0, "ano", ano)
    linhas = []
    for m in (MESES if tem_meses else []):
        dias = calendar.monthrange(ano, m)[1]
        f, h = d[f"FIC_{m:02d}"], d[f"DIC_{m:02d}"]
        t = pd.DataFrame({"fic": f, "dic": h, "chance": chance(f.to_numpy(), dias), "b": d.bairro_nome})
        gm = t.groupby("b")
        linhas.append(pd.DataFrame({"ano": ano, "mes": m, "bairro_nome": gm.size().index,
                                    "consumidores": gm.size().values, "fic_medio": gm.fic.mean().values,
                                    "dic_medio": gm.dic.mean().values, "chance_dia": gm.chance.mean().values}))
    mes_tab = pd.concat(linhas, ignore_index=True) if linhas else pd.DataFrame()
    return ano_tab, mes_tab


def validar_conjuntos(d: pd.DataFrame, ano: int) -> list[dict]:
    """Média dos consumidores por conjunto contra o DEC/FEC oficial do ano (soma dos meses)."""
    if "FIC_01" in d:
        d = d.assign(fic=d[[f"FIC_{m:02d}" for m in MESES]].sum(axis=1), dic=d[[f"DIC_{m:02d}" for m in MESES]].sum(axis=1))
    else:
        d = d.assign(fic=d.FIC_ANO, dic=d.DIC_ANO)
    med = d.groupby("CONJ")[["fic", "dic"]].mean()
    cont = Path(str(CONTINUIDADE).format(d=str(ano)[2]))
    of = duckdb.sql(f"""
        with u as (select distinct IdeConjUndConsumidoras, SigIndicador, AnoIndice, NumPeriodoIndice, VlrIndiceEnviado
                   from '{cont.as_posix()}')
        select IdeConjUndConsumidoras::int conj, SigIndicador ind, sum(VlrIndiceEnviado) v
        from u where AnoIndice = {ano} and SigIndicador in ('DEC','FEC') and NumPeriodoIndice between 1 and 12
        group by all""").df()
    of = of.pivot_table(index="conj", columns="ind", values="v", aggfunc="first")
    saida = []
    for conj, r in med.iterrows():
        if conj in of.index and len(d[d.CONJ == conj]) >= 1000:
            saida.append({"ano": ano, "conjunto_cod": int(conj), "consumidores": int((d.CONJ == conj).sum()),
                          "fic_medio": round(float(r.fic), 3), "fec_oficial": round(float(of.loc[conj, "FEC"]), 3),
                          "dic_medio": round(float(r.dic), 3), "dec_oficial": round(float(of.loc[conj, "DEC"]), 3)})
    return saida


def calibrar(d: pd.DataFrame, validacao: list[dict]) -> tuple[pd.DataFrame | None, str]:
    """Multiplica FIC e DIC de cada casa pelo fator oficial/base do seu conjunto. None se o ano não serve."""
    fic = d[[f"FIC_{m:02d}" for m in MESES]].sum(axis=1) if "FIC_01" in d else d.FIC_ANO
    comum = fic.value_counts(normalize=True).iloc[0] if len(fic) else 1.0
    if comum > PREENCHIMENTO_MAX:
        return None, f"FIC de preenchimento ({comum:.0%} das casas com o mesmo valor)"
    ff = {c["conjunto_cod"]: c["fec_oficial"] / c["fic_medio"] for c in validacao if c["fic_medio"] > 0}
    fd = {c["conjunto_cod"]: c["dec_oficial"] / c["dic_medio"] for c in validacao if c["dic_medio"] > 0}
    lo, hi = FATOR_CALIBRA
    bons = [c for c in ff if c in fd and lo <= ff[c] <= hi and lo <= fd[c] <= hi]
    fora = sorted(set(ff) - set(bons))
    manter = d.CONJ.isin(bons)
    if manter.mean() < CALIBRA_MIN_CASAS:
        return None, f"só {manter.mean():.0%} das casas em conjuntos calibráveis (fora: {fora})"
    d = d[manter].copy()
    ff, fd = {c: ff[c] for c in bons}, {c: fd[c] for c in bons}
    kf, kd = d.CONJ.map(ff).to_numpy(), d.CONJ.map(fd).to_numpy()
    for c in d.columns:
        if c.startswith("FIC_"):
            d[c] = d[c].to_numpy() * kf
        elif c.startswith("DIC_"):
            d[c] = d[c].to_numpy() * kd
    return d, (f"calibrado por conjunto: FIC × {min(ff.values()):.2f}…{max(ff.values()):.2f}; "
               f"{manter.mean():.0%} das casas" + (f"; fora: {fora}" if fora else ""))


def poligonos_osm() -> gpd.GeoSeries:
    """Polígonos dos bairros no OSM (admin_level 10), montados das linhas externas da relação."""
    pol = {}
    for e in json.loads(OSM_BAIRROS.read_text(encoding="utf-8"))["elements"]:
        nome = oficial(e.get("tags", {}).get("name")) if e["type"] == "relation" else None
        if not nome:
            continue
        linhas = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                  for m in e["members"] if m["type"] == "way" and m.get("role") == "outer" and m.get("geometry")]
        partes = list(polygonize(unary_union(linhas)))
        if partes:
            pol[nome] = unary_union(partes)
    return gpd.GeoSeries(pol, crs=4326)


def checar_mapa(d: pd.DataFrame, ano: int) -> dict:
    """Transformador do consumidor dentro do polígono OSM do bairro (ou a ≤ 300 m)."""
    camada = "UNTRMT" if mensal(ano) else "UNTRD"     # modelo antigo: transformador de distribuição
    tr = pyogrio.read_dataframe(caminho(ano), layer=camada, columns=["COD_ID", "MUN"], where=f"MUN='{MANAUS_IBGE}'")
    tr = tr.drop_duplicates("COD_ID").to_crs(31980).set_index("COD_ID")
    poligonos = poligonos_osm().to_crs(31980).buffer(300)
    x = d[d.bairro_origem == "nome"][["UNI_TR_MT", "bairro_nome"]]
    x = x[x.bairro_nome.isin(poligonos.index) & x.UNI_TR_MT.isin(tr.index)]
    pts = gpd.GeoSeries(tr.geometry.reindex(x.UNI_TR_MT).values, crs=31980)
    dentro = pts.within(gpd.GeoSeries(poligonos.reindex(x.bairro_nome).values, crs=31980), align=False)
    por = pd.Series(dentro.values, index=x.bairro_nome.values).groupby(level=0).mean()
    return {"bairros_com_poligono": int(len(poligonos)), "consumidores_checados": int(len(x)),
            # endereço da conta e mapa discordam muito: a página avisa (ex.: "Distrito Industrial" no Japiim)
            "divergentes": sorted(k for k, v in por.items() if v < DIVERGE),
            "dentro_geral": round(float(dentro.mean()), 4),
            "dentro_por_bairro": {k: round(float(v), 4) for k, v in por.sort_values().items()}}


def main() -> dict:
    regioes = dict(duckdb.sql(f"select distinct regiao_cod, regiao_nome from '{REGIOES.as_posix()}'").fetchall())
    anos, meses, calibrados, rel = [], [], [], {"min_consumidores": MIN_CONSUMIDORES, "anos": {}}
    for ano in sorted(GDB):
        d = ler_consumidores(ano)
        d, r = atribuir_bairro(d)
        r["validacao_conjuntos"] = validar_conjuntos(d, ano)
        piores = [max(abs(c["fic_medio"] / c["fec_oficial"] - 1), abs(c["dic_medio"] / c["dec_oficial"] - 1))
                  for c in r["validacao_conjuntos"]]
        if not piores or max(piores) > TOLERA_OFICIAL:
            # o DIC/FIC por casa não fecha com o indicador oficial: o ano não serve (2019–2022 na Amazonas Energia)
            rel.setdefault("anos_rejeitados", {})[str(ano)] = {
                "motivo": f"média das casas difere do DEC/FEC oficial em até {max(piores, default=float('nan')):.0%}",
                "consumidores": r["consumidores"], "sem_bairro": r["sem_bairro"],
                "validacao_conjuntos": r["validacao_conjuntos"]}
            dc, como = calibrar(d, r["validacao_conjuntos"])
            rel["anos_rejeitados"][str(ano)]["calibracao"] = como
            if dc is not None:
                a, _ = agregar(dc, ano, regioes)
                a = a[a.consumidores >= MIN_CONSUMIDORES].assign(calibrado=True)
                calibrados.append(a)
                rel["anos_rejeitados"][str(ano)]["bairros_calibrados"] = int(len(a))
            print(f"{ano}: REJEITADO ({rel['anos_rejeitados'][str(ano)]['motivo']}); {como}", flush=True)
            continue
        r["mapa"] = checar_mapa(d, ano)
        a, m = agregar(d, ano, regioes)
        escondidos = a[a.consumidores < MIN_CONSUMIDORES]
        r["bairros_publicados"] = int((a.consumidores >= MIN_CONSUMIDORES).sum())
        r["bairros_abaixo_do_minimo"] = sorted(escondidos.bairro_nome)
        ok = set(a[a.consumidores >= MIN_CONSUMIDORES].bairro_nome)
        anos.append(a[a.bairro_nome.isin(ok)])
        if len(m):
            meses.append(m[m.bairro_nome.isin(ok)])
        rel["anos"][str(ano)] = r
        print(f"{ano}: {r['consumidores']} consumidores, {r['sem_bairro']} sem bairro, "
              f"{r['bairros_publicados']} bairros; vizinhos concordam {r['vizinhos_concordam_geral']:.1%}; "
              f"no mapa {r['mapa']['dentro_geral']:.1%}", flush=True)
    a = pd.concat(anos, ignore_index=True).sort_values(["ano", "bairro_nome"], kind="stable")
    m = pd.concat(meses, ignore_index=True).sort_values(["ano", "mes", "bairro_nome"], kind="stable")
    for t in (a, m):
        for c in t.select_dtypes("float").columns:
            t[c] = t[c].round(6)
    a.to_parquet(SAIDA / "bairro_ano.parquet", index=False)
    m.to_parquet(SAIDA / "bairro_mes.parquet", index=False)
    if calibrados:   # anos reprovados, calibrados por conjunto: só para o perfil do bairro (analise/prever_bairro_ano.py)
        c = pd.concat(calibrados, ignore_index=True).sort_values(["ano", "bairro_nome"], kind="stable")
        for col in c.select_dtypes("float").columns:
            c[col] = c[col].round(6)
        c.to_parquet(SAIDA / "bairro_ano_calibrado.parquet", index=False)
    rel["zona_rural"] = ZONA_RURAL
    (SAIDA / "relatorio_bairros.json").write_text(json.dumps(rel, indent=2, ensure_ascii=False), "utf-8")
    return rel


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()

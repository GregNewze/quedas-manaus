"""Exporta os números da página "Vai faltar luz hoje?" (front/bairros.js).

Lê a base por bairro (analitico/bairro_ano e bairro_mes), o teste do ajuste de hoje
(analise/resultados_fator_hoje.json) e baixa a previsão do tempo dos próximos 16 dias (Open-Meteo,
mesmos 5 pontos da cidade usados no resto do estudo). A previsão bruta fica guardada em
data/bruto/clima/agora/AAAA-MM-DD.json.

A página não calcula nada além de escolher o dia de hoje na previsão: cada número sai daqui.
A chance mostrada como "hoje" é a ESTIMATIVA do bairro (campo "estimativa"): nível da cidade no último
ano × quanto o bairro costuma ficar acima ou abaixo da cidade em 2020–2025 (2020–2022 calibrados por
conjunto). Ganhou do último ano encolhido em 2024 e em 2025 (analise/prever_bairro_ano.py). A faixa
"baixo…alto" vem dos erros dessa conta nos dois anos testados (percentis 10 e 90). Os números oficiais
de cada ano continuam em "anos" (histórico). O ajuste por mês e por chuva prevista NÃO acerta melhor
(ver analise/fator_hoje.py).

    python pipeline/exportar_bairros.py            # baixa a previsão de agora
    python pipeline/exportar_bairros.py --sem-rede # usa a última previsão guardada
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bairros_nomes import _APELIDOS, chave  # noqa: E402
from baixar_clima import PONTOS, UA  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
ANO = (RAIZ / "data/analitico/bairro_ano.parquet").as_posix()
MES = (RAIZ / "data/analitico/bairro_mes.parquet").as_posix()
FATOR = RAIZ / "analise/resultados_fator_hoje.json"
AGORA = RAIZ / "data/bruto/clima/agora"
SAIDA = RAIZ / "front/bairros.js"
SAIDA_SITE = RAIZ / "site/bairros.js"   # versão na Vercel (busca a previsão ao vivo; esta é a reserva)
ANOS = (2024, 2025)
DIARIAS = ["precipitation_sum", "precipitation_probability_max", "wind_gusts_10m_max", "temperature_2m_max"]

NOMES_REGIAO = {"JOAO PAULO": "João Paulo", "SANTO ANTONIO": "Santo Antônio", "SAO JOSE": "São José",
                "REDENCAO": "Redenção", "MUTIRAO": "Mutirão", "MARAPATA": "Marapatá", "V 8": "V-8"}


def regiao(nome) -> str | None:
    if not isinstance(nome, str) or not nome:
        return None
    t = nome.title()
    for a, b in ((" Iii", " III"), (" Ii", " II")):
        t = t.replace(a, b)
    return NOMES_REGIAO.get(nome, t)


def baixar_previsao() -> dict:
    """Previsão diária para os 5 pontos; guarda o bruto e devolve a média da cidade por dia."""
    lats = ",".join(str(p[0]) for p in PONTOS.values())
    lons = ",".join(str(p[1]) for p in PONTOS.values())
    r = requests.get("https://api.open-meteo.com/v1/forecast", headers=UA, timeout=60, params={
        "latitude": lats, "longitude": lons, "daily": ",".join(DIARIAS),
        "timezone": "America/Manaus", "forecast_days": 16})
    r.raise_for_status()
    bruto = {"baixado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "url": r.url, "dados": r.json()}
    AGORA.mkdir(parents=True, exist_ok=True)
    (AGORA / f"{bruto['baixado_em'][:10]}.json").write_text(json.dumps(bruto, ensure_ascii=False), encoding="utf-8")
    return bruto


def ultima_previsao() -> dict:
    arqs = sorted(AGORA.glob("*.json"))
    if not arqs:
        raise SystemExit("nenhuma previsão guardada em data/bruto/clima/agora; rode sem --sem-rede")
    return json.loads(arqs[-1].read_text(encoding="utf-8"))


def media_cidade(bruto: dict) -> list[dict]:
    pts = bruto["dados"] if isinstance(bruto["dados"], list) else [bruto["dados"]]
    dias = pts[0]["daily"]["time"]
    out = []
    for i, dia in enumerate(dias):
        lin = {"dia": dia}
        for v in DIARIAS:
            vals = [p["daily"][v][i] for p in pts if p["daily"][v][i] is not None]
            lin[v] = round(sum(vals) / len(vals), 1) if vals else None
        lin["chuva_max_ponto"] = max((p["daily"]["precipitation_sum"][i] or 0) for p in pts)
        out.append(lin)
    return out


def estimativas() -> tuple[dict, dict]:
    """Perfil do bairro (todos os anos, com os calibrados) × cidade no último ano + faixa dos erros do teste."""
    sys.path.insert(0, str(RAIZ / "analise"))
    import numpy as np
    import prever_bairro_ano as pb
    t, rel = pb.tabela().dropna(), pb.perfis()
    erros = []
    for alvo in (2024, 2025):                      # o mesmo cálculo, feito só com anos anteriores
        prev = pb.prever(t, alvo, 2000, 0, rel)["perfil"]
        erros.append(np.log(t["chance_dia"][alvo] / prev))
    lo, hi = np.exp(np.quantile(np.concatenate(erros), [0.1, 0.9]))
    ult = max(int(a) for a in ANOS)
    cid = pb.cidade(t, ult)
    perfil = rel[[a for a in rel.columns if a <= ult]].mean(axis=1)
    est = {b: {"chance": round(float(cid * v), 5), "baixo": round(float(cid * v * lo), 5),
               "alto": round(float(cid * v * hi), 5), "perfil": round(float(v), 3),
               "anos_perfil": int(rel.loc[b, [a for a in rel.columns if a <= ult]].notna().sum())}
           for b, v in perfil.items() if np.isfinite(v)}
    meta = {"metodo": "perfil", "base_ano": ult, "faixa_mult": [round(float(lo), 3), round(float(hi), 3)],
            "faixa_testada_em": [2024, 2025], "anos_perfil": [int(a) for a in rel.columns if a <= ult]}
    return est, meta


EST: dict = {}

# Comparador: tamanho da diferença entre dois bairros (pior ÷ melhor), em faixas; a última vai até o infinito.
# Abaixo de 1,1× o site diz "quase a mesma chance" e não mostra frase de confiança: esses pares ficam fora.
FAIXAS_RAZAO = (1.1, 1.25, 1.5, 2.0, 3.0)
PARES_CONFIANCA = ((2023, 2024), (2024, 2025))


def confianca_por_razao(t, pares: tuple[tuple[int, int], ...] = PARES_CONFIANCA) -> dict:
    """Para cada faixa de diferença: em que fração dos pares de bairros o pior num ano continuou pior no
    seguinte. Empate no 2º ano conta como "não manteve"; bairro com chance 0 em algum ano fica de fora;
    pares com diferença < 1,1× só são contados em "quase_iguais". `t` tem as colunas bairro_nome, ano, chance_dia
    (a chance oficial de cada ano, da BDGD; o site compara a estimativa de vários anos, que varia menos, então
    a tabela tende a ser conservadora)."""
    from itertools import combinations
    c = t.pivot_table(index="bairro_nome", columns="ano", values="chance_dia")
    cont = [[0, 0] for _ in FAIXAS_RAZAO]                       # [pares, mantém] por faixa
    quase = 0
    for y1, y2 in pares:
        s = c[[y1, y2]].dropna()
        s = s[(s[y1] > 0) & (s[y2] > 0)]
        for a, b in combinations(s.index, 2):
            pior, melhor = (a, b) if s.at[a, y1] >= s.at[b, y1] else (b, a)
            r = s.at[pior, y1] / s.at[melhor, y1]
            if r < FAIXAS_RAZAO[0]:
                quase += 1
                continue
            i = max(k for k, de in enumerate(FAIXAS_RAZAO) if r >= de)
            cont[i][0] += 1
            cont[i][1] += int(s.at[pior, y2] > s.at[melhor, y2])
    ates = list(FAIXAS_RAZAO[1:]) + [None]
    return {"anos": [[int(a), int(b)] for a, b in pares], "base": "chance oficial de cada ano (BDGD)",
            "quase_iguais": quase,
            "faixas": [{"de": de, "ate": ate, "pares": n, "mantem": round(m / n, 4) if n else None}
                       for de, ate, (n, m) in zip(FAIXAS_RAZAO, ates, cont)]}


def alerta() -> dict:
    """Faixas do alerta de agora (analise/teste_alerta_agora.py): chuva do CEMADEN nas últimas 3 h perto do
    conjunto × chance de começar queda por clima nas 3 h seguintes, no teste (fev/2024+). A página mostra a
    razão contra uma hora sem chuva, não a chance em si (a chance é do conjunto inteiro, não de uma casa)."""
    r = json.loads((RAIZ / "analise/resultados_alerta_agora.json").read_text("utf-8"))
    f = r["chance_por_chuva_cemaden_3h"]
    base = f["sem chuva"]["chance_queda_3h"]
    return {"faixas": [{"nome": k, "de_mm": v["de_mm"], "ate_mm": v["ate_mm"], "horas": v["horas"],
                        "razao": round(v["chance_queda_3h"] / base, 2)} for k, v in f.items()],
            "ganho_logloss_%": r["cem"]["ganho_sobre_regua_%"], "teste_desde": "2024-02"}


def bairros() -> tuple[list[dict], dict]:
    a = duckdb.sql(f"select * from '{ANO}' where ano in {ANOS} order by bairro_nome, ano").df()
    m = duckdb.sql(f"select ano, mes, bairro_nome, chance_dia, fic_medio, dic_medio from '{MES}' "
                   f"where ano in {ANOS} order by bairro_nome, ano, mes").df()
    apelidos = {}
    for k, v in _APELIDOS.items():
        apelidos.setdefault(v, []).append(k.title())
    lista = []
    for nome, g in a.groupby("bairro_nome", sort=True):
        b = {"nome": nome, "busca": sorted({chave(nome)} | {chave(x) for x in apelidos.get(nome, [])}), "anos": {}}
        for _, r in g.iterrows():
            mm = m[(m.bairro_nome == nome) & (m.ano == r.ano)]
            b["anos"][str(int(r.ano))] = {
                "consumidores": int(r.consumidores),
                "chance": round(float(r.chance_dia), 5),
                "p10": round(float(r.chance_dia_p10), 5), "p90": round(float(r.chance_dia_p90), 5),
                "quedas_ano": round(float(r.fic_medio), 1), "horas_ano": round(float(r.dic_medio), 1),
                "sem_queda": round(float(r.parcela_sem_queda), 4),
                "regiao": regiao(r.regiao_nome), "conjunto": int(r.conjunto_cod),
                "meses": [round(float(x), 5) for x in mm.chance_dia],
            }
        if nome in EST:
            b["estimativa"] = EST[nome]
        lista.append(b)
    # cidade: média pesada pelos consumidores, por ano e por mês
    cidade = {}
    for ano in ANOS:
        s = a[a.ano == ano]
        w = s.consumidores
        sm = m[m.ano == ano].merge(s[["bairro_nome", "consumidores"]], on="bairro_nome")
        cidade[str(ano)] = {
            "chance": round(float((s.chance_dia * w).sum() / w.sum()), 5),
            "quedas_ano": round(float((s.fic_medio * w).sum() / w.sum()), 1),
            "horas_ano": round(float((s.dic_medio * w).sum() / w.sum()), 1),
            "consumidores": int(w.sum()),
            "meses": [round(float((g.chance_dia * g.consumidores).sum() / g.consumidores.sum()), 5)
                      for _, g in sm.groupby("mes", sort=True)],
        }
    return lista, cidade


def main(sem_rede: bool) -> dict:
    global EST
    bruto = ultima_previsao() if sem_rede else baixar_previsao()
    EST, meta_est = estimativas()
    lista, cidade = bairros()
    pub = [b for b in lista if "estimativa" in b and str(meta_est["base_ano"]) in b["anos"]]
    w = [b["anos"][str(meta_est["base_ano"])]["consumidores"] for b in pub]
    cidade["estimativa"] = {"chance": round(sum(b["estimativa"]["chance"] * x for b, x in zip(pub, w)) / sum(w), 5)}
    f = json.loads(FATOR.read_text(encoding="utf-8"))
    dados = {
        "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "previsao_baixada_em": bruto["baixado_em"],
        "ano_principal": "2025",
        "bairros": lista,
        "cidade": cidade,
        "estimativa": meta_est,
        "alerta": alerta(),
        "confianca": confianca_por_razao(duckdb.sql(
            f"select bairro_nome, ano, chance_dia from '{ANO}' where ano between 2023 and 2025").df()),
        # ganho da estimativa sobre o método anterior (último ano encolhido), 2024 e 2025, em % do erro
        "estimativa_ganho": [json.loads((RAIZ / "analise/resultados_bairro_ano.json").read_text("utf-8"))["alvos"][a]["perfil_enc"]["ganho_sobre_encolhido_%"][0] for a in ("2024", "2025")],
        "previsao": media_cidade(bruto),
        "teste_hoje": {
            "teste": f["teste"],
            "ganho_total": f["ganho_total_sobre_tipica_%"],
            "ganho_chuva": f["ganho_chuva_sobre_mes_%"],
            "ganho_mes": f["ganho_mes_sobre_tipica_%"],
            "calibracao": f["calibracao_teste"],
            "veredito": f["veredito"],
        },
    }
    texto = "window.BAIRROS = " + json.dumps(dados, ensure_ascii=False) + ";\n"
    SAIDA.write_text(texto, encoding="utf-8")
    SAIDA_SITE.write_text(texto, encoding="utf-8")
    return dados


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sem-rede", action="store_true")
    d = main(ap.parse_args().sem_rede)
    print(f"{len(d['bairros'])} bairros, previsão de {d['previsao'][0]['dia']} a {d['previsao'][-1]['dia']} -> {SAIDA}")

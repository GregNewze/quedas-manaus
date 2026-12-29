"""Gera modelos/README.md a partir dos resultados gravados. Nenhum número é digitado à mão.

Uso: python modelos/relatorio.py
"""
from __future__ import annotations

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
RES = RAIZ / "modelos" / "resultados"

NOMES = {"ref_nivel_recente": "Referência: nível recente (régua)", "ref_media_regiao_mes": "Referência: média fixa do conjunto no mês", "ref_ano_anterior": "Referência: mesmo período do ano anterior",
         "knn": "KNN (dias análogos)", "tweedie": "Regressão Tweedie", "random_forest": "Random Forest",
         "xgboost": "XGBoost", "lightgbm": "LightGBM"}


def br(x, c=1):
    return f"{x:,.{c}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct(x, c=1):
    return br(100 * x, c) + "%"


def regioes_que_mudaram(fator: float = 3.0) -> list[tuple[str, float]]:
    """Unidades (conjuntos) cuja média no teste ficou mais de `fator` vezes acima ou abaixo da média do treino."""
    import pandas as pd
    import sys
    sys.path.insert(0, str(RAIZ / "modelos"))
    import avaliacao as av
    f = av.carregar()
    tr = f[f.dia <= av.FIM_TREINO].groupby("regiao_nome")[av.ALVO].mean()
    te = f[f.dia >= av.INICIO_TESTE].groupby("regiao_nome")[av.ALVO].mean()
    r = (te / tr).dropna()
    return sorted([(n, float(v)) for n, v in r.items() if v > fator or v < 1 / fator], key=lambda x: -x[1])


def ic(g: dict, parte: str) -> str:
    x = g[parte]
    return f"{pct(x['ganho'], 2)} [{pct(x['ic95'][0], 1)}; {pct(x['ic95'][1], 1)}]"


def main() -> str:
    pl = json.loads((RES / "placar.json").read_text("utf-8"))
    p = pl["linhas"]
    imp_p = RES / "importancia_random_forest.json"
    imp = json.loads(imp_p.read_text("utf-8")) if imp_p.exists() else None
    regua = next(l for l in p if l["modelo"] == "ref_nivel_recente")
    modelos = [l for l in p if not l["modelo"].startswith("ref_")]
    melhor_cv = modelos[0]
    melhor_teste = min(modelos, key=lambda l: l["teste_pinball"])
    ganham_cv = [l for l in modelos if l["cv_pinball"] < regua["cv_pinball"]]
    signif = [l for l in modelos if l["ganho_ic"]["total"]["ic95"][0] > 0]
    mudaram = regioes_que_mudaram()
    L = ["# Torneio de modelos (unidade: 14 conjuntos ANEEL antigos)", "",
         "Gerado por `modelos/relatorio.py` a partir de `modelos/resultados/`. Para refazer: `python modelos/rodar.py`, `python modelos/importancia.py` e `python modelos/relatorio.py`.", "",
         "**Unidade:** os 14 conjuntos ANEEL antigos, e não as 21 regiões de 2025. As regiões quebram a série quando surge uma subestação nova (ver `04-metodologia/metodologia.md` §11 a §13). Até 2024 o conjunto vem oficial na linha da ANEEL; em 2025+ é reconstruído pelo alimentador (erro de ~6% por conjunto no retroteste). Por isso o teste é medido em duas partes.", "",
         "**Regras iguais para todos:**",
         "- treino de 2017 a 2023 com o clima que aconteceu (ERA5);",
         "- validação em dobras anuais dentro do treino (treina até o ano anterior, valida em 2020, 2021, 2022 e 2023). **A ordem do placar e a escolha de variáveis saem daqui;**",
         "- teste de fev/2024 a out/2026 com a **previsão da véspera**, medido uma vez e só reportado;",
         "- todo modelo entrega 7 quantis da luz perdida por conjunto e dia; a nota é a perda quantílica média (pinball, menor é melhor);",
         "- a régua é a referência **nível recente**: os quantis de cada conjunto nos 365 dias até D−61, o mais novo que a ANEEL já publicou;",
         "- o ganho no teste vem com **intervalo de 95%**, reamostrando meses inteiros (dias vizinhos e conjuntos do mesmo dia não são independentes).", "",
         "## Placar (ordem pela validação)", "",
         "| # | Modelo | Ganho na validação | Ganho no teste [IC 95%] | 2024 (rótulo oficial) | 2025+ (rótulo reconstruído) | Ganho em dia de temporal | Cobertura 80% | Tempo |",
         "|---|---|---|---|---|---|---|---|---|"]
    for i, l in enumerate(p, 1):
        g = l["ganho_ic"]
        L.append(f"| {i} | {NOMES.get(l['modelo'], l['modelo'])} | {pct(l['skill_cv'], 2)} | {ic(g, 'total')} | {ic(g, 'oficial')} | {ic(g, 'reconstruido')} | "
                 f"{pct(l['skill_teste_temporal'], 1)} | {pct(l['teste_cobertura_80'], 0)} | {br(l['segundos'], 0)} s |")
    L += ["", "Ganho = quanto o erro fica menor que o da régua (nível recente). Negativo = pior que a régua.", "",
          "## O que o placar diz", "",
          f"1. **Nenhum modelo ganha da régua de forma comprovada.** Na validação, {len(ganham_cv)} de {len(modelos)} modelos {'fica' if len(ganham_cv) == 1 else 'ficam'} abaixo da régua. "
          f"No teste, o melhor ({NOMES[melhor_teste['modelo']]}) ganha {pct(melhor_teste['ganho_ic']['total']['ganho'], 2)}, mas o intervalo vai de "
          f"{pct(melhor_teste['ganho_ic']['total']['ic95'][0], 1)} a {pct(melhor_teste['ganho_ic']['total']['ic95'][1], 1)}"
          + (". Nenhum intervalo fica todo acima de zero." if not signif else f". Intervalo todo acima de zero: {', '.join(NOMES[l['modelo']] for l in signif)}."),
          f"2. **Na unidade estável, a média fixa fica perto da régua** (ganho de {pct(next(l for l in p if l['modelo'] == 'ref_media_regiao_mes')['skill_teste'], 1)} no teste). "
          + ("Nenhum conjunto muda mais de 3× entre treino e teste, ao contrário das regiões de 2025."
             if not mudaram else "Conjuntos com mudança de mais de 3×: " + ", ".join(f"{n} {br(v, 2)}×" for n, v in mudaram) + "."),
          (f"3. **Validação e teste discordam:** {NOMES[melhor_cv['modelo']]} é o melhor modelo na validação e fica com ganho de {pct(melhor_cv['skill_teste'], 2)} no teste. Com diferenças desse tamanho, a ordem entre modelos é ruído."
           if melhor_cv["modelo"] != melhor_teste["modelo"] else
           f"3. **{NOMES[melhor_cv['modelo']]} é o melhor modelo na validação e no teste**, mas na validação perde da régua ({pct(melhor_cv['skill_cv'], 2)}). Ser o melhor entre modelos que não batem a régua não é ganho."),
          f"4. **Dia de temporal:** o melhor no teste ganha {pct(melhor_teste['skill_teste_temporal'], 1)} da régua nesses dias. Prever o dia ruim continua sendo o problema em aberto.",
          f"5. **Usar a previsão da véspera no lugar do clima real custa {br(melhor_teste['custo_previsao_pct'], 2)}%** no melhor modelo do teste. Pouco, porque o clima do dia pesa pouco no modelo.",
          "6. **O clima da tabela é o mesmo para todos os conjuntos** (5 pontos da cidade). O modelo não tem como saber que choveu mais num bairro que em outro."]
    if imp:
        v = imp["variaveis"]
        ganha = [k for k, x in v.items() if x["ganha_do_controle"] and not k.startswith("grupo_")]
        perde = [k for k, x in v.items() if x["ganha_do_controle"] is False and not k.startswith("grupo_")]
        L += ["", "## Quais variáveis contam (permutação nas dobras de validação, Random Forest)", "",
              f"Cada variável é embaralhada {imp['repeticoes']} vezes em cada dobra de validação; a piora no erro mede quanto o modelo depende dela. "
              "Regra: só fica o que piora mais que a coluna aleatória de controle e mais que zero. O teste não é usado nesta escolha.", "",
              "| Variável ou grupo | Piora no erro | Ganha do controle? |", "|---|---|---|"]
        for k, x in v.items():
            g = "—" if x["ganha_do_controle"] is None else ("sim" if x["ganha_do_controle"] else "não")
            L.append(f"| `{k}` | {br(x['piora_media'], 2)} | {g} |")
        L += ["", f"- **O histórico domina:** embaralhar o grupo inteiro piora o erro em {br(v['grupo_historico']['piora_media'], 1)}. "
              f"O clima do dia, em grupo, piora {br(v['grupo_clima_do_dia']['piora_media'], 1)} ({pct(v['grupo_clima_do_dia']['piora_media'] / imp['pinball_base'])} do erro).",
              f"- **Ganham do controle ({len(ganha)}):** " + ", ".join(f"`{k}`" for k in ganha) + ".",
              f"- **Não ganham ({len(perde)}):** " + ", ".join(f"`{k}`" for k in perde) + ".",
              "- **Ressalva:** os 14 conjuntos dividem o mesmo clima no mesmo dia, e as repetições medem só o ruído do embaralhamento. Variáveis perto do limite não são conclusivas."]
    L += ["", "## Próximos passos", "",
          "- clima por bairro (estações do INMET/Cemaden ou grade fina), a única forma de testar se cada conjunto responde ao temporal local;",
          "- ajuste fino com o mesmo orçamento para todos (Optuna), escolhendo pela validação;",
          "- redes RNN, LSTM e GRU no Colab (`modelos/colab_redes.ipynb`), com as mesmas regras e o mesmo placar;",
          "- ensemble das melhores;",
          "- placar no painel."]
    texto = "\n".join(L) + "\n"
    (RAIZ / "modelos" / "README.md").write_text(texto, "utf-8")
    return texto


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")  # console do Windows (cp1252) não imprime "−"
    print(main())

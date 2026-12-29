"""Importância por permutação nas dobras de validação: quanto o erro piora quando embaralhamos uma variável.

Regra do torneio: uma variável candidata só fica se piorar o erro mais que a coluna aleatória de controle.
Também embaralha grupos inteiros (todo o clima do dia, todo o histórico), porque variáveis parecidas
se cobrem umas às outras quando embaralhadas uma a uma.

Uso: python modelos/importancia.py random_forest
Saída: modelos/resultados/importancia_<modelo>.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import avaliacao as av  # noqa: E402
from leves import FABRICAS_LEVES, VARIAVEIS  # noqa: E402

GRUPOS = {
    "grupo_clima_do_dia": [v for v in VARIAVEIS if v.startswith("wx_")],
    "grupo_historico": [v for v in VARIAVEIS if v.startswith("hist_")],
    "grupo_calendario": [v for v in VARIAVEIS if v.startswith("cal_")],
    "grupo_passado_e_fogo": ["passado_chuva_anteontem", "passado_dias_sem_chuva_forte", "fogo_7d_z"],
}


def permutar(m, dados, colunas, rng):
    t = dados.copy()
    p = rng.permutation(len(t))
    for c in colunas:                       # mesma permutação para o grupo todo: preserva a relação entre elas
        t[c] = t[c].to_numpy()[p]
    return av.pinball(t[av.ALVO], av.ordenar_quantis(m.predict(t)))


def pioras(m, dados, alvos: dict, repeticoes: int, rng) -> dict:
    """Para cada variável ou grupo: lista de pioras (uma por repetição) ao embaralhar em `dados`."""
    base = av.pinball(dados[av.ALVO], av.ordenar_quantis(m.predict(dados)))
    return {k: [permutar(m, dados, cols, rng) - base for _ in range(repeticoes)] for k, cols in alvos.items()}, base


def aplicar_regra(por_var: dict) -> dict:
    """Fica quem tem a menor piora acima da maior piora do controle aleatório E acima de zero.
    (Embaralhar o controle pode até melhorar o erro, quando a árvore usou o ruído em divisões inúteis;
    sem o piso de zero, uma variável sem efeito nenhum passaria na regra.)"""
    ctrl = max(max(por_var["ctrl_aleatorio"]), 0.0)
    out = {}
    for k, d in por_var.items():
        out[k] = {"piora_media": float(np.mean(d)), "piora_min": float(np.min(d)), "piora_max": float(np.max(d)),
                  "ganha_do_controle": None if k == "ctrl_aleatorio" else bool(np.min(d) > ctrl)}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["piora_media"]))


def main(nome: str = "random_forest", repeticoes: int = 10) -> dict:
    """Mede nas dobras de validação (2020–2023), nunca no teste: a escolha de variáveis não pode olhar o teste.
    Em cada repetição, a piora é a média das 4 dobras."""
    f = av.carregar()
    treino, _, _ = av.divisao(f)
    alvos = {v: [v] for v in VARIAVEIS} | GRUPOS
    rng = np.random.default_rng(42)
    por_dobra, bases = [], []
    for ano, tr, va in av.dobras(treino):
        m = FABRICAS_LEVES[nome]().fit(tr)
        p, b = pioras(m, va, alvos, repeticoes, rng)
        por_dobra.append(p); bases.append(b)
    media = {k: list(np.mean([p[k] for p in por_dobra], axis=0)) for k in alvos}
    r = {"modelo": nome, "onde": "dobras de validação 2020–2023 (o teste não é usado)", "pinball_base": float(np.mean(bases)),
         "repeticoes": repeticoes,
         "regra": "fica se a menor piora entre as repetições supera a maior piora do controle aleatório e zero",
         "ressalva": "as 21 regiões dividem o mesmo clima no mesmo dia; repetições medem o ruído do embaralhamento, não o da amostra de dias",
         "variaveis": aplicar_regra(media)}
    (av.RAIZ / "modelos" / "resultados" / f"importancia_{nome}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
    return r


if __name__ == "__main__":
    r = main(*(sys.argv[1:2] or ["random_forest"]))
    for k, v in r["variaveis"].items():
        print(f"{k:32s} {v['piora_media']:7.2f}  [{v['piora_min']:6.2f}, {v['piora_max']:6.2f}]  {v['ganha_do_controle']}")

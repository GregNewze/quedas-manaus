"""Recortes geográficos do estudo. Ampliar o projeto = acrescentar um escopo aqui.

Cada escopo diz como reconhecer as linhas dele em cada formato da ANEEL:
- formato antigo (2017–2025): pela distribuidora e pela lista de conjuntos;
- formato novo (2026+): pela distribuidora e pela mesma lista de conjuntos (o código IBGE
  vem só no formato novo; usamos conjuntos nos dois para a série ser comparável).
`conjuntos=None` significa "todos os conjuntos da distribuidora".
"""

ESCOPOS = {
    "manaus": {
        "descricao": "Manaus (capital), conjuntos urbanos da distribuidora do Amazonas",
        "distribuidora_like": "%amazonas%",
        "conjuntos": (
            # divisão vigente até 2024
            13002, 13004, 13006, 13007, 13008, 13009, 13010, 13011, 13012, 13013, 13014,
            15798, 15799, 15800,
            # divisão vigente a partir de 2025
            17366, 17367, 17368, 17369, 17370, 17373, 17374, 17375, 17378, 17379, 17380,
            17381, 17382, 17383, 17384, 17385, 17387, 17388, 17389, 17390, 17393,
        ),
    },
    "amazonas": {
        "descricao": "Toda a área da distribuidora do Amazonas (capital e interior)",
        "distribuidora_like": "%amazonas%",
        "conjuntos": None,
    },
}

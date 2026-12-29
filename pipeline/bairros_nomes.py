"""Nomes de bairro de Manaus: do jeito que a distribuidora escreve (campo BRR da BDGD) para o nome oficial.

Os 63 bairros oficiais (Lei municipal 1.401/2010). A BDGD escreve o mesmo bairro de vários jeitos
("N SRA DAS GRACAS", "N.S. DAS GRAÇAS", "NOSSA SRA DAS GRAÇAS"); `oficial()` resolve isso.
Nome que não dá para atribuir com segurança a um bairro (ex.: "SAO JOSE", que pode ser
São José Operário ou não) fica sem bairro: melhor não contar do que contar no lugar errado.
"""
from __future__ import annotations

import re
import unicodedata

OFICIAIS = (
    "Adrianópolis", "Aleixo", "Alvorada", "Armando Mendes", "Betânia", "Cachoeirinha", "Centro",
    "Chapada", "Cidade de Deus", "Cidade Nova", "Colônia Antônio Aleixo", "Colônia Oliveira Machado",
    "Colônia Santo Antônio", "Colônia Terra Nova", "Compensa", "Coroado", "Crespo", "Da Paz",
    "Distrito Industrial I", "Distrito Industrial II", "Dom Pedro", "Educandos", "Flores",
    "Gilberto Mestrinho", "Glória", "Japiim", "Jorge Teixeira", "Lago Azul", "Lírio do Vale",
    "Mauazinho", "Monte das Oliveiras", "Morro da Liberdade", "Nossa Senhora Aparecida",
    "Nossa Senhora das Graças", "Nova Cidade", "Nova Esperança", "Novo Aleixo", "Novo Israel",
    "Parque 10 de Novembro", "Petrópolis", "Planalto", "Ponta Negra", "Praça 14 de Janeiro",
    "Presidente Vargas", "Puraquequara", "Raiz", "Redenção", "Santa Etelvina", "Santa Luzia",
    "Santo Agostinho", "Santo Antônio", "São Francisco", "São Geraldo", "São Jorge",
    "São José Operário", "São Lázaro", "São Raimundo", "Tancredo Neves", "Tarumã", "Tarumã-Açu",
    "Vila Buriti", "Vila da Prata", "Zumbi dos Palmares",
)
ZONA_RURAL = "Zona rural"


def chave(nome: str | None) -> str:
    """Maiúsculas, sem acento, sem pontuação, espaços únicos: 'N.S. das Graças' -> 'N S DAS GRACAS'."""
    if not nome:
        return ""
    s = unicodedata.normalize("NFKD", str(nome)).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    return " ".join(s.split())


# grafias da BDGD (já passadas por chave()) que não são o nome oficial escrito por extenso
_APELIDOS = {
    "PARQUE DEZ": "Parque 10 de Novembro",
    "PARQUE DEZ DE NOVEMBRO": "Parque 10 de Novembro",
    "PARQUE 10": "Parque 10 de Novembro",
    "PRACA 14": "Praça 14 de Janeiro",
    "DOM PEDRO I": "Dom Pedro",
    "D PEDRO I": "Dom Pedro",
    "DISTRITO INDUSTRIAL": "Distrito Industrial I",
    "DISTRI INDUSTRIAL II": "Distrito Industrial II",
    "DIST INDUSTRIAL II": "Distrito Industrial II",
    "N SRA DAS GRACAS": "Nossa Senhora das Graças",
    "N S DAS GRACAS": "Nossa Senhora das Graças",
    "NOSSA SRA DAS GRACAS": "Nossa Senhora das Graças",
    "N SRA APARECIDA": "Nossa Senhora Aparecida",
    "N SENHORA APARECIDA": "Nossa Senhora Aparecida",
    "NOSSA SRA APARECIDA": "Nossa Senhora Aparecida",
    "APARECIDA": "Nossa Senhora Aparecida",
    "ZUMBI": "Zumbi dos Palmares",
    "BAIRRO DA PAZ": "Da Paz",
    "ALVORADA I": "Alvorada",
    "ALVORADA II": "Alvorada",
    "ALVORADA III": "Alvorada",
    "COL TERRA NOVA II": "Colônia Terra Nova",
    "COL TERRA NOVA III": "Colônia Terra Nova",
    "LIRIO DO VALE II": "Lírio do Vale",
    "TARUMA ACU": "Tarumã-Açu",
    "RURAL": ZONA_RURAL,
    "ZONA RURAL": ZONA_RURAL,
    "RURAL FLUVIAL": ZONA_RURAL,
    "RURAL TERRESTRE": ZONA_RURAL,
    "RURAL TERRA FIRME": ZONA_RURAL,
}
_POR_CHAVE = {chave(n): n for n in OFICIAIS}
_POR_CHAVE.update({k: v for k, v in _APELIDOS.items()})


def _sem_prefixo(k: str) -> str:
    # "COL SANTO ANTONIO" -> "COLONIA SANTO ANTONIO"
    return re.sub(r"^COL ", "COLONIA ", k)


def oficial(nome_bdgd: str | None) -> str | None:
    """Nome oficial do bairro, 'Zona rural', ou None quando não dá para saber."""
    k = chave(nome_bdgd)
    return _POR_CHAVE.get(k) or _POR_CHAVE.get(_sem_prefixo(k))

"""Camadas da suíte.

Os testes marcados com @pytest.mark.dados conferem números contra a base em data/ (5 GB,
refeita pelos scripts de pipeline/). Sem essa pasta, como no CI do GitHub, eles são pulados
e o motivo aparece no relatório. Todo o resto (regras, site, segurança, API) roda em qualquer lugar.
"""
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
TEM_DADOS = (RAIZ / "data").is_dir()


def pytest_configure(config):
    config.addinivalue_line("markers", "dados: precisa da base em data/ (refeita por pipeline/)")


def pytest_collection_modifyitems(config, items):
    if TEM_DADOS:
        return
    pular = pytest.mark.skip(reason="sem data/: rode o pipeline para conferir os números")
    for item in items:
        if "dados" in item.keywords:
            item.add_marker(pular)

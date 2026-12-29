# Evidência: o arquivo de interrupções de 2025 da ANEEL foi publicado em dobro

**Verificado em 24/12/2026**, versão do portal com "última modificação" em 12/11/2026 (arquivo gerado em `DatGeracaoConjuntoDados = 2026-11-12`).

## Conclusão
Não é uma característica dos dados: é erro de publicação. Cada registro aparece **pelo menos duas vezes**, em todas as 52 distribuidoras.

1. **19.424.656 linhas, só 9.694.184 distintas** (50,09%). No Amazonas, 325.746 → 162.873 (exatos 50%).
2. **Nenhuma linha aparece uma vez só.** Toda multiplicidade é par (2, 4, 6…), assinatura de uma carga feita duas vezes.
3. **O erro está no CSV original** (dentro do ZIP), não só na conversão para Parquet: a 2ª e a 3ª linhas do CSV já são idênticas.
4. **A prova decisiva:** recalculando o DEC/FEC oficial do Amazonas a partir do arquivo:
   - 2024 (arquivo correto): 37,57 h / 21,77, contra o oficial 37,58 / 21,77 ✔
   - 2025 **bruto**: 80,85 h / 50,15, o dobro do real ✘
   - 2025 **sem duplicatas**: 40,43 h / 25,08, contra o oficial 40,44 / 25,09 ✔

   Ou seja: a versão sem duplicatas reproduz o número oficial, e a versão publicada dobra tudo.

## Já se sabia?
- Na ANEEL não há nota, aviso ou errata na página do conjunto (descrição do recurso e metadados conferidos via API em 24/12/2026).
- Não achamos relato público do problema nem registro de que a ANEEL tenha sido avisada.

## Detalhe secundário
O campo `hash` do ZIP de 2025 no portal (`53d7e060…`) não bate com o arquivo servido (`ca385e3b…`), embora o tamanho bata. Provavelmente é o hash de uma versão anterior.

## Como reproduzir
```
python evidencias/2025-arquivo-duplicado/verificar.py
```
Saída completa em [resultado.txt](resultado.txt). Os arquivos de origem e os sha256 estão em `data/bruto/aneel/interrupcoes/manifest.json`.

## Decisão no projeto
A padronização remove as duplicatas exatas de qualquer ano, e o pipeline **para** se encontrar mais de 1% de duplicatas num arquivo novo. Assim, se a ANEEL corrigir ou repetir o erro, a gente fica sabendo.

## Atualização (24/12/2026, mais tarde)
- **2020 também:** 7,2% de linhas repetidas no Amazonas; sem duplicatas, 14 de 14 conjuntos de Manaus batem com o DEC oficial, contra 0 de 14 como publicado.
- **O arquivo oficial de indicadores DEC/FEC** (`indicadores-continuidade-coletivos-*.parquet`, gerado em 05/12/2026) também tem cada linha repetida (2020–2029: 8,8 mi linhas, 5,3 mi distintas). Somar os meses sem `DISTINCT` dobra o DEC oficial.
- Depois de remover as duplicatas dos dois lados, o nosso DEC por conjunto bate com o oficial em 152 de 154 conjunto×ano (`pipeline/validar_dec.py`).

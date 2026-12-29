# Vai faltar luz hoje no seu bairro?

[![testes](https://github.com/GregNewze/quedas-manaus/actions/workflows/testes.yml/badge.svg)](https://github.com/GregNewze/quedas-manaus/actions/workflows/testes.yml)
[![site](https://img.shields.io/badge/site-luz--manaus.vercel.app-548CFF)](https://luz-manaus.vercel.app)

Estudo aberto sobre onde, por que e quando a luz cai em Manaus. Foram 10 anos de quedas registradas na ANEEL
(~600 mil em Manaus), a rede elétrica casa por casa e cinco fontes de chuva. O resultado virou um site:
você digita o bairro, o endereço ou o CEP e vê a chance de ficar sem luz hoje.

**[luz-manaus.vercel.app](https://luz-manaus.vercel.app)**

<p align="center">
  <img src="docs/site.png" width="68%" alt="Página inicial no computador">
  <img src="docs/site-celular.png" width="22%" alt="Página inicial no celular">
</p>

> **Em uma frase:** antes de modelar eu conferi os dados e achei erros nos arquivos oficiais. Testei se a
> previsão do tempo ajudava a prever quedas e ela não ajudou. Mudei a pergunta, de "vai cair amanhã?" para
> "está chovendo forte perto de você agora?", e aí o sinal apareceu.

## Como funciona

```mermaid
flowchart LR
  subgraph Fontes
    A[ANEEL<br>interrupções + DEC/FEC] --- B[BDGD<br>rede e consumidores]
    C[ERA5 · INMET<br>Open-Meteo] --- D[CEMADEN<br>12 pluviômetros]
    E[IBGE · OSM<br>limites dos bairros]
  end
  Fontes --> F[data/bruto<br>intocado + sha256]
  F --> G[data/padronizado<br>sem duplicatas, Manaus]
  G -->|validar_dec.py<br>bate com o oficial| H[data/analitico<br>bairro × ano, conjunto × hora]
  H --> I[analise/ e modelos/<br>testes de hipótese, torneio, MLflow]
  H --> J[exportar_*.py<br>só bairros com 100+ casas]
  J --> K[site estático<br>Vercel]
  D -->|últimas 3 h| L[/api/chuva<br>função serverless/]
  L --> K
```

DuckDB e Python fazem o processamento local, que não custa nada. O site é HTML com GSAP e não tem
framework. A única parte com servidor é a função que lê a chuva ao vivo, com a senha do CEMADEN guardada
só nas variáveis sensíveis do Vercel.

## 1. A pergunta

Manaus tem bairros com 7 vezes mais quedas que outros, mas ninguém consegue consultar o próprio bairro.
A pergunta deste projeto é: **qual a chance de uma casa do meu bairro ficar sem luz hoje, e a chuva muda
essa chance?**

O detalhamento está em [01-fundamento](01-fundamento/fundamentacao.md), [02-problematica](02-problematica/problematica.md),
[03-proposta](03-proposta/proposta.md) e [04-metodologia](04-metodologia/metodologia.md). O diário de cada
decisão sobre os dados está em [04-metodologia/diario-dos-dados.md](04-metodologia/diario-dos-dados.md).

## 2. O que estava errado nos dados (e como eu provei)

Toda base foi conferida contra um número oficial antes de entrar em qualquer modelo.

| Problema | Como apareceu | O que foi feito |
|---|---|---|
| **O arquivo de 2025 da ANEEL vem com metade das linhas duplicadas**, no Brasil inteiro | Só a versão sem duplicatas bate com o DEC/FEC oficial de Manaus (40,44 h / 25,09 vezes) | Duplicatas removidas por regra e reproduzíveis em [evidencias/2025-arquivo-duplicado](evidencias/2025-arquivo-duplicado) |
| O mapa das regiões foi redesenhado em 2025 (de 14 para 21 conjuntos) | Algumas regiões "pioraram" de 3× a 60× de um ano para o outro, sem mudança de verdade | Os modelos usam os 14 conjuntos antigos, que são estáveis, e 2025 foi reconstruído por repartição proporcional |
| As bases da rede de 2019 a 2022 não fecham com o oficial | Diferença de até 99% contra o DEC/FEC | Rejeitadas automaticamente (tolerância de 10%). 2020–2022 foram recuperadas calibrando por conjunto, e 2019 ficou de fora (vazia) |
| A causa da queda mudou de formato em 2021 | Quebra na série por causa | O alvo por causa só usa 2021 em diante |
| Sensores do CEMADEN com leituras impossíveis | 9 leituras fora da física | Viram "sem dado". Só entram estações com leitura recente |

**A conferência final:** somando as interrupções padronizadas, o DEC de cada conjunto bate com o oficial
da ANEEL em **152 de 154 conjunto × ano, dentro de 2%** (`pipeline/validar_dec.py`).

## 3. O que eu testei e não funcionou

Os resultados negativos ficaram no projeto. Eles explicam por que o site mostra o que mostra.

| Hipótese | Resultado (intervalo de 95%) | Conclusão |
|---|---|---|
| A previsão de chuva da véspera melhora a chance do dia | ganho de −0,03% [−1,18; 0,77] no teste de jan/2024 a out/2026 | Não melhora. A véspera nunca previu um dia de 30 mm ou mais |
| Um modelo de ML ganha de uma régua simples ("o nível recente") | Melhor no teste (Random Forest): +1,15% [−0,3; 2,7]. Na validação, 0 de 5 modelos ganham | O sinal é fraco. Mais modelo não resolve |
| O nível do Rio Negro (a seca) muda as quedas | Seca contra normal: −1%, p = 0,90 (FEC oficial, 154 meses) | Não muda. O rio ficou fora |
| A chuva da grade ERA5 (~28 km) explica as quedas | AUC 0,56, mesmo na mesma hora | A grade é grossa demais para chuva de bairro |

O torneio completo, com régua, KNN, Tweedie, Random Forest, XGBoost e LightGBM, mesmo split temporal e
tudo no MLflow, está em [modelos/README.md](modelos/README.md).

## 4. O que funcionou

**O gargalo era a resolução da chuva, não o algoritmo.** Quanto mais perto o pluviômetro, mais ele explica:

- a vantagem da estação do INMET sobre a grade cai com a distância: ρ = −0,73 [−0,78; −0,22];
- correlação com as quedas por clima: CEMADEN no chão **0,213**, INMET 0,198 e ERA5 0,132.

Daí saiu o **alerta de agora**. A chuva das últimas 3 horas nos 12 pluviômetros do CEMADEN, ponderada pela
distância até você, prevê quedas nas 3 horas seguintes. O ganho em log-loss foi de **+1,42% [0,99; 1,87]**,
o primeiro intervalo inteiro acima de zero do projeto. Depois de 20 mm ou mais, quedas começaram **2,8×**
mais que em horas sem chuva.

**A chance do bairro** vem do FIC de cada consumidor na rede da distribuidora (556 mil unidades em
Manaus), agregado por bairro: chance de um dia com queda = 1 − e^(−FIC/365). O número de hoje é o
"perfil" do bairro em relação à cidade, com média de 2020 a 2025, e a faixa provável aparece junto.

## 5. O produto

- **Busca** por bairro, endereço, CEP, localização do aparelho ou clique no mapa dos 63 bairros (IBGE, Censo 2022).
- **Privacidade:** só bairros com 100 consumidores ou mais, nunca uma casa. O endereço vai do navegador direto
  para o OpenStreetMap/ViaCEP e o site não guarda nada. A estatística de visitas é anônima.
- **Segurança:**
  - CSP sem `unsafe-inline` em script, com SRI nos scripts externos, HSTS e `frame-ancestors 'none'`,
    gerados por [pipeline/seguranca_site.py](pipeline/seguranca_site.py);
  - a função `/api/chuva` não lê nada do visitante;
  - numa revisão eu achei e fechei um furo: um `?x=` no endereço passava por fora do cache e fazia login
    no CEMADEN a cada pedido. Agora a função recusa parâmetros, guarda 10 minutos, junta pedidos
    simultâneos e espera 15 minutos se o login falhar.
- **Responsivo** de 320 a 1440 px, conferido por um script que mede o que vaza da tela, os toques menores
  que 32 px e as letras menores que 12 px.

## 6. Qualidade

- **259 testes em camadas:**
  - **unidade:** as regras dão o resultado feito à mão;
  - **integração:** o pipeline monta o esperado;
  - **conferência:** o número bate com o oficial e o site mostra o que a base diz.
- **CI:** o GitHub Actions roda a cada push os 130 testes que não precisam da base de 5 GB (regras, site,
  segurança, API). Os outros, marcados `@pytest.mark.dados`, rodam localmente depois do pipeline.
- **Reprodutível:** o pipeline refeito do zero dá resultados idênticos byte a byte. As somas paralelas do
  DuckDB mudavam a 10ª casa decimal, então tudo é arredondado em 6 casas.
- **Sem vazamento do futuro:** a validação é temporal. As variáveis respeitam o atraso de ~2 meses com que
  a ANEEL publica e o clima só entra até D−2.

## Limitações conhecidas

- **O FIC da rede não conta as quedas "expurgadas"** (falha externa, alívio de carga, emergência). Por isso
  o número do site pode ficar abaixo do real, de 14% a 43% conforme a região em 2025. A correção proposta,
  FIC × fator da região, ainda não foi aplicada.
- Ninguém sabe a hora da próxima queda. O site mostra uma chance típica e um alerta de risco maior, não uma previsão exata.
- A ANEEL publica com ~2 meses de atraso e não existe mapa público de quedas ao vivo.
- Ruas na divisa de dois bairros podem cair no vizinho.

## Estrutura

| Pasta | Conteúdo | Situação |
|---|---|---|
| [01-fundamento](01-fundamento/fundamentacao.md) | fontes que provam o problema (ANEEL, TCU, BNDES, Procon, imprensa, academia) | pronto, com pendências listadas |
| [02-problematica](02-problematica/problematica.md) | o problema, as 4 perguntas, as hipóteses e o fora do escopo | rascunho para revisar |
| [03-proposta](03-proposta/proposta.md) | ferramenta de apoio à previsão (não é a solução) | rascunho para revisar |
| [04-metodologia](04-metodologia/metodologia.md) | estudo das opções de alvo, dados, modelos, Monte Carlo e features | atualizada a cada decisão |
| `pipeline/` | baixar → padronizar → montar → exportar (uma fonte por script) | |
| `analise/` · `modelos/` | testes de hipótese com resultado em JSON; torneio de modelos com MLflow | |
| `site/` | o que está no ar (HTML estático + `api/chuva.js`) | |
| `tests/` | a suíte em camadas | |
| `evidencias/` | provas reproduzíveis dos erros achados nos dados oficiais | |

## Como rodar do zero

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Linux/Mac: .venv/bin/pip
python pipeline/baixar_aneel.py        # bruto: interrupções e DEC/FEC oficiais (~vários GB)
python pipeline/baixar_clima.py        # bruto: ERA5, previsões arquivadas, previsão da véspera, INMET
python pipeline/padronizar.py          # padronizado: Manaus, sem duplicatas, alimentador→região, causas
python pipeline/validar_dec.py         # confere nosso DEC com o oficial por conjunto×ano
python pipeline/padronizar_clima.py    # padronizado: clima hora a hora (média e máximo dos 5 pontos; INMET −4 h)
python pipeline/montar_analitico.py    # analítico: as 21 regiões de 2025 (painel e análise), por hora e por dia
python pipeline/montar_analitico.py --unidade conjunto   # analítico: os 14 conjuntos ANEEL antigos (unidade dos modelos)
python pipeline/baixar_queimadas.py     # bruto: focos de queimada do INPE (satélite de referência) a até 300 km
python pipeline/padronizar_queimadas.py # padronizado: focos por dia a até 50, 150 e 300 km
python pipeline/baixar_osm.py          # bruto: limites dos bairros e nomes de lugares (OpenStreetMap)
python pipeline/baixar_bdgd.py         # bruto: BDGD 2024 e 2025 da distribuidora (mapa da rede e DIC/FIC por consumidor, ~750 MB)
python pipeline/montar_bairros.py      # analítico: chance de queda por bairro (63 bairros + zona rural), 2024 e 2025
python analise/fator_hoje.py          # a chuva prevista e o mês mudam a chance de hoje? (teste 2024+)
python pipeline/exportar_bairros.py    # front/bairros.js: página por bairro + previsão dos próximos 16 dias
python pipeline/exportar_mapa.py       # site/mapa.js: limites dos 63 bairros (IBGE, Censo 2022) para o mapa e a busca por endereço
python analise/rio_vs_quedas.py        # o nível do Rio Negro muda as quedas? (ANA + FEC oficial 2014–2026: não)
python pipeline/baixar_cemaden.py      # chuva dos 12 pluviômetros do CEMADEN em Manaus (conta PED no .env). Fonte: Dados da Rede Observacional do Cemaden/MCTIC
python analise/teste_cemaden.py        # CEMADEN × INMET × ERA5: qual chuva explica melhor as quedas por clima
python modelos/cemaden_torneio.py      # torneio + chuva CEMADEN: só o que se sabe na véspera, e o "teto" com a chuva do próprio dia
python analise/teste_alerta_agora.py   # alerta de agora: chuva das últimas 3 h prevê queda nas próximas 3 h?
# site/api/chuva.js (Vercel): chuva das últimas 3 h do CEMADEN para o alerta; credenciais só em env vars sensíveis do Vercel
python pipeline/seguranca_site.py      # gera site/vercel.json (CSP com hash dos scripts embutidos + cabeçalhos); rodar após mexer em <script> do index.html
python analise/teste_chuva_local.py    # chuva local importa? INMET × ERA5 pela distância da estação (~5 min)
python analise/eda.py                  # análise exploratória: analise/README.md, figuras e resultados_eda.json
python pipeline/montar_features.py     # tabela de variáveis por conjunto (só o que se saberia na véspera)
python analise/investigar_regioes.py   # por que as regiões de 2025 quebram a série (metodologia §11)
python pipeline/montar_features.py --unidade regiao && python analise/viabilidade_alimentador.py   # alimentador × região (§12, ~7 min)
python modelos/rodar.py                # torneio: referências e modelos leves; placar em modelos/resultados/
python modelos/importancia.py          # quais variáveis ganham da coluna aleatória
python modelos/relatorio.py            # modelos/README.md gerado dos resultados
python pipeline/exportar_front.py      # front/dados.js: os números do painel (lê também o resultado da análise)
pytest -q                              # regras (rodam sem dados) + checagens da saída
```

Painel: abra `front/index.html` no navegador (funciona com duplo clique).
Busca por bairro ("Vai faltar luz hoje?"): `front/bairro.html`. Versão publicada: `site/` em https://luz-manaus.vercel.app
(busca por bairro, endereço, CEP, localização do aparelho ou clique no mapa; o endereço vai só do navegador para o
OpenStreetMap/ViaCEP e o site não guarda nada). Para publicar de novo: `cd site && vercel deploy --prod`.

Etapas: `data/bruto` (intocado, com sha256 no manifesto) → `data/padronizado` → `data/analitico`.
São o equivalente às camadas bronze/prata/ouro, com nomes em português.

## Fontes e créditos

- **ANEEL**: Dados Abertos, interrupções de energia e indicadores de continuidade (DEC/FEC).
- **INMET**: Instituto Nacional de Meteorologia, dados históricos das estações automáticas (A101 Manaus).
- **Open-Meteo**: *Weather data by [Open-Meteo.com](https://open-meteo.com/)*, licença [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). APIs Historical Weather, Historical Forecast e Previous Runs.
- **ERA5**: Hersbach et al. (2023), ERA5 hourly data, Copernicus Climate Change Service (C3S) Climate Data Store, via Open-Meteo.
- **BDGD**: Base de Dados Geográfica da Distribuidora, ANEEL (Amazonas Energia).
- **CEMADEN**: Dados da Rede Observacional do Cemaden/MCTIC.
- **IBGE**: malha de bairros, Censo 2022. **OpenStreetMap**: © colaboradores do OpenStreetMap (ODbL); busca de endereço via Nominatim. **ViaCEP**: busca de CEP.
- **ANA**: nível do Rio Negro em Manaus (estação 14990000). **INPE**: focos de queimada (BDQueimadas).

# Metodologia (estudo em andamento)

Este documento é um estudo, não uma decisão fechada. Cada seção traz as opções, o que a literatura usa, a minha recomendação e o que falta decidirmos juntos. A regra que vale para tudo: **começar simples, e cada complicação tem que provar com número que vale a pena.**

---

## 1. O que exatamente vamos prever

Isso vem antes de qualquer modelo, porque muda tudo.

- **Unidade:** uma linha por **região (conjunto) × dia**. Alimentador × dia é mais fino, mas em Manaus são ~334 alimentadores e a maioria dos dias tem zero quedas por alimentador. Começamos com as **21 regiões** (conjuntos da divisão de 2025) e descemos depois, se der.
- **Região de cada queda:** cada alimentador vai para a região que concentra mais consumidor×hora dele em 2025+. A regra vale para **todos os anos**, para a série não quebrar na virada 2024→2025. O conjunto real da linha fica guardado à parte, para a validação do DEC. Cerca de 5% do consumidor×hora de 2025+ cai fora dessa região principal.
- **Alvo, três candidatos:**
  - (a) **número de quedas** no dia (contagem);
  - (b) **consumidor × hora sem luz** no dia (o que dói de verdade; cauda pesada);
  - (c) **probabilidade de um dia ruim** (ex.: acima do percentil 90 da região, **calculado só com os dados de treino de cada janela**).
- **Recomendação:** prever (b) por quantis e derivar (c) dele. (a) entra como alvo auxiliar.
- **Decidido (2026-12-25): o que entra no alvo.** Entra tudo o que nasce **dentro** da rede de Manaus, com ou sem expurgo. Os casos de emergência e de "dia crítico" entram com marca, porque costumam ser justamente os dias de tempo ruim. O que vem **de fora** sai do alvo principal e fica num alvo separado, `ch_externo`, só para descrição: origem externa ou ONS (expurgo 8, categoria `externa`) e alívio de carga pedido pelo sistema (expurgo 7). São cerca de 9% do consumidor×hora. Blecaute da rede nacional não é problema da rede de Manaus.
- **Decidido (2026-12-25): base hora a hora.** A tabela base é **região × hora**. Cada queda é repartida pelas horas de relógio em que durou, o que resolve de graça as quedas que passam da meia-noite. Os níveis dia e bloco de 6 h (madrugada, manhã, tarde, noite) saem dessa base por soma. Motivo: as quedas de clima têm horário. Dados de 2021+: pico entre 11 h e 15 h (7,6% às 14 h) e um repique às 19 h, quando chegam as tempestades da tarde. As demais quedas têm pico às 8–9 h, provavelmente manutenção. Já há queda começando em ~21% das horas×região, então a base não é vazia demais.
- **Plano de modelos:** primeiro o modelo **diário**, porque a previsão do tempo acerta melhor o dia do que a hora. Depois o modelo por **bloco de 6 h**, comparado no mesmo teste. Ele só fica se ganhar.
- **Separar por causa?** O clima explica árvore e raio, mas talvez não falha de equipamento. Proposta: um modelo para quedas "sensíveis ao clima" e outro para o total, e comparar. ⟶ **decidir juntos depois da análise exploratória.**

## 2. Dados

| Dado | Para quê | Fonte | Observação |
|---|---|---|---|
| Interrupções da ANEEL (2017–2026) | o alvo | dados abertos ANEEL (Parquet) | ~2 meses de atraso; códigos de região mudam com o tempo |
| Estação INMET A101 Manaus (horária) | clima observado, ponto único; conferência das grades | portal INMET | ~1% de falhas; **hora em UTC** (−4 h para Manaus) |
| ERA5 (reanálise) | clima passado em grade de ~25 km | [Open-Meteo Historical](https://open-meteo.com/en/docs/historical-weather-api) | 2017+, completo; os 5 pontos da cidade caem em **2 células** |
| Previsões arquivadas | clima de modelo de previsão em grade fina (~7 km) | [Open-Meteo Historical Forecast](https://open-meteo.com/en/docs/historical-forecast-api) (2021+) | costura o **início** de cada rodada: é quase observação, **não** é o que se sabia na véspera. Sem `lightning_potential` (nulo em Manaus) |
| **Previsão da véspera** | o que a previsão **dizia** 1 e 2 dias antes | [Open-Meteo Previous Runs](https://open-meteo.com/en/docs/previous-runs-api) | **só 2024+**. É isso que o modelo terá na vida real |
| **Ensemble** (dezenas de cenários do tempo) | incerteza do tempo → Monte Carlo | [Open-Meteo Ensemble](https://open-meteo.com/en/docs/ensemble-api) (ECMWF 51 membros, GFS 31) | histórico de membros é curto (desde ~2024, confirmar) |
| Raios | descarga atmosférica | a pesquisar (INPE/ELAT, GLM do satélite GOES) | opcional |
| Calendário | consumo e manutenção programada | — | — |

**Armadilha principal:** treinar com o clima que **aconteceu** e usar na prática o clima **previsto** faz o modelo parecer melhor do que é. Por isso a validação final usa a **previsão da véspera (Previous Runs, 2024+)**: treino com o clima observado, teste com o previsto, e o relatório mostra a diferença entre os dois.

**Um fato que molda o desenho:** num mesmo dia, o clima é quase igual para a cidade inteira (o ERA5 tem resolução grossa e a estação é uma só). Logo, **o clima diz "quando", e a região diz "onde"**. O modelo precisa aprender **como cada região reage** ao mesmo tempo ruim (interação clima × vulnerabilidade da região).

## 3. "Usar um modelo que já existe como consulta"

Faz sentido, mas no lugar certo:

- **Para o tempo, sim, usamos modelos prontos e nunca treinamos o nosso.** Os modelos de previsão do tempo (ECMWF, GFS e os de IA do Google, como o WeatherNext, que o Open-Meteo também serve) são consultados e viram as features de clima. Treinar um modelo de tempo seria absurdo para este projeto.
- **Para as quedas, não existe modelo pronto de Manaus.** O nosso é criado do zero, em cima do histórico da ANEEL.
- **Opcional:** modelos fundacionais de série temporal (Chronos, TimesFM) como **comparação**, para ver se um modelo genérico ganha do nosso. Se o nosso não ganhar deles, isso também é achado.

## 4. Candidatos de modelo

| Modelo | Por que considerar | Contra |
|---|---|---|
| **Linha de base:** média da região no mesmo mês ou dia da semana | todo modelo tem que ganhar dela | — |
| **GLM Poisson / Binomial Negativa** | interpretável, coeficiente = peso de cada variável | pouco flexível |
| **LightGBM com objetivo Tweedie/Poisson** | padrão para tabela; lida com muitos zeros | dá só um número |
| **LightGBM quantílico** (quantis 10, 50 e 90) | dá a faixa; a literatura indica quantis por causa da cauda pesada das quedas | quantis podem se cruzar; precisa calibrar |
| **Floresta de regressão quantílica (QRF)** | usada nos modelos de quedas por tempestade (ex.: UConn) | mais lenta, menos ajustável |
| **Modelos distribucionais** (NGBoost, GBM de local-escala-forma) | preveem a distribuição inteira | mais complexos |

**Recomendação:** linha de base → GLM → LightGBM Tweedie → **LightGBM quantílico**, comparados lado a lado. QRF e os distribucionais entram só se o quantílico decepcionar. Tudo roda em CPU, em segundos ou minutos: não precisa de GPU.

## 5. Monte Carlo (as 20 mil simulações)

Ele entra em dois lugares, e os dois são baratos:

1. **Incerteza do tempo.** A previsão vem em dezenas de cenários (ensemble). Rodamos o modelo em cada cenário e juntamos os resultados. A literatura mostra que a média do ensemble prevê quedas melhor que uma previsão única.
2. **Risco da cidade inteira.** Com a distribuição prevista de cada região, sorteamos ~20 mil "amanhãs" possíveis e respondemos perguntas do tipo "qual a chance de mais de 50 mil consumidores × hora sem luz amanhã?". Para isso, é preciso modelar a correlação entre regiões, porque uma tempestade atinge várias regiões ao mesmo tempo. Sem isso, o Monte Carlo subestima o risco.

20 mil simulações de 21 regiões levam segundos em CPU.

## 6. Features e "pesos": como decidir o que vale

**Candidatas (para estudar, não usar todas):**
- **Clima do dia (previsto):** chuva total e máxima por hora, rajada máxima, vento médio, temperatura máxima e mínima, umidade, CAPE (energia para tempestade). Para cada variável, a média **e o máximo** entre os 5 pontos da cidade, porque a tempestade cai em algum lugar. (A probabilidade de chuva só existe a partir de 2024, então fica fora do treino.)
- **Clima acumulado:** chuva nos 3 e 7 dias anteriores (solo encharcado derruba árvore), dias seguidos de calor.
- **Vulnerabilidade da região:** taxa histórica de quedas, mistura de causas (quanto é árvore, quanto é equipamento), tamanho (número de consumidores), quedas recentes (rede "doente"), **com atraso de 60+ dias**, porque a ANEEL publica com ~2 meses de atraso e na operação real não se sabe o mês passado. Toda taxa histórica é calculada só dentro da janela de treino.
- **Calendário:** mês, dia da semana, estação chuvosa ou seca. (Feriados descartados em 2026-12-25: o dia da semana já pesa pouco.)
- **Regime:** antes ou depois da troca de controle (quebra estrutural).

**Como medir se uma feature vale:**
1. **Ablação:** treinar com e sem o grupo (ex.: sem clima) e medir a perda na validação. Isso responde à pergunta 2 da problemática.
2. **Importância por permutação e SHAP:** o "peso" de cada variável, e se ele faz sentido físico (ex.: rajada pesa mais para árvore).
3. **Cortar o redundante:** chuva de 3 e de 7 dias dizem quase a mesma coisa. Fica a que ganha.
4. **Teste de sanidade:** uma coluna aleatória de controle. Toda feature que pesar menos que ela sai.

## 7. Validação (o que convence um engenheiro sênior)

- **Divisão no tempo, nunca aleatória:** treinar no passado e testar no futuro (ex.: treino 2017–2023, teste 2024–2026, que é o período em que existe previsão da véspera), com janelas que avançam mês a mês.
- **Métricas:** pinball loss (quantis), **cobertura** (a faixa de 80% contém a realidade em ~80% das vezes?), CRPS e Brier/AUC para o "dia ruim". Sempre comparando com a linha de base.
- **Armadilhas que vamos documentar:** clima observado versus previsto; o atraso de 2 meses da ANEEL; regiões que mudam de código; a troca de controle mudando o padrão; e apagões de transmissão contaminando o alvo.

## 8. O que decidimos juntos (próximos passos)

**Atualização (2026-12-25): a análise exploratória foi feita** (`analise/README.md`). Decisões que saíram dela:
- alvo principal (b), luz perdida total por região e dia, por quantis, 2017–2026; (c) derivado dele;
- alvo secundário só de clima, de 2021 em diante (a causa muda de registro em 2021);
- mês/época e histórico da região (atraso ≥ 60 dias) são variáveis obrigatórias; a rajada do ERA5 crua sai;
- em vez de um modelo só, um **torneio** com regras iguais para todos: referências, KNN, Tweedie, Random Forest, XGBoost, LightGBM, RNN/LSTM/GRU e combinação dos melhores.

Plano original:

1. Análise exploratória da série 2017–2026: a H1 (concentração) e a relação bruta entre chuva e quedas.
2. Com isso, decidir: alvo (b) ou (c), e separar ou não por causa.
3. Montar a linha de base e o primeiro LightGBM quantílico.
4. Rodar a ablação do clima e ver se o clima vale mesmo.
5. Só então: ensemble e Monte Carlo.

## Referências lidas até agora

- [Forecasting overhead distribution line failures using weather data and gradient-boosted location, scale and shape models (arXiv 2209.03495)](https://arxiv.org/pdf/2209.03495)
- [Probabilistic forecasting of weather-driven faults in electricity networks (arXiv 2603.01653)](https://arxiv.org/html/2603.01653v1): ensemble de 51 membros, até 4 dias
- [Power outage forecasting: methods, results, and uncertainty](https://researchgate.net/publication/329692335_Power_outage_forecasting_Methods_results_and_uncertainty)
- [Development of a Thunderstorm Outage Prediction Model (OSU)](https://u.osu.edu/riskresearchhub/files/2020/05/2018-06-22-Development-of-a-Thunderstorm-Outage-Prediction-Model.pdf): QRF
- [Predicting power outages during winter storms with nonparametric ML (Springer)](https://link.springer.com/article/10.1007/s43762-025-00222-9): RF × XGBoost × LightGBM × CatBoost
- [The effect of lead-time weather forecast uncertainty on outage prediction](https://pdfs.semanticscholar.org/9d43/0733296f00a617e5ee8e9f87ceb5c22a184f.pdf)
- [Quantile Extreme Gradient Boosting for Uncertainty Quantification (arXiv 2304.11732)](https://arxiv.org/pdf/2304.11732)
- [Data-driven approaches to forecasting weather-induced outages (tese UNCC)](https://ninercommons.charlotte.edu/record/2724/files/sharma_uncc_0694D_13789.pdf)
- [UConn: High-Resolution Weather Forecasting / Outage Prediction Model](https://www.eversource.uconn.edu/grid-resilience/high-resolution-weather-forecasting/)

## 9. Arquitetura (decidido em 24/12/2026)

Tudo local e simples: o foco do projeto é dado, pipeline e ML, não nuvem.

- **Ferramentas:** Python + DuckDB (SQL sobre arquivos Parquet) + pytest para as regras de validação.
- **Três etapas, cada uma numa pasta:**
  - `data/bruto/`: arquivos como chegaram, com sha256 e manifesto ;
  - `data/padronizado/`: um formato só, sem duplicatas, só Manaus, causas traduzidas, linhas problemáticas marcadas;
  - `data/analitico/`: região × dia com alvo, clima e calendário; é o que o modelo lê.
- **Portável:** as etapas só leem e escrevem arquivos, então trocar a pasta local por um bucket (GCS ou S3) depois é mudar o caminho, não o código. Isso fica dito no README, sem ser implementado agora.
- **Fora por enquanto:** nuvem, dbt/Dataform, orquestrador, star schema.

### Onde cada parte roda (decidido em 24/12/2026)
- **No PC (leve):** download, padronização, montagem da tabela analítica e testes. DuckDB lê os Parquet sem carregar tudo na memória.
- **No Google Colab (conta Google AI Pro do dono do projeto):** treino, busca de hiperparâmetros, validação no tempo e Monte Carlo. Assim o PC não fica pesado.
  - Ponte: a tabela analítica (região × dia, poucos MB) vai para uma pasta do Google Drive; o notebook do repositório (`notebooks/`) abre no Colab, lê do Drive e salva modelos e resultados de volta.
  - O Colab pode desconectar: o treino salva o progresso no Drive (checkpoint) a cada etapa.
  - A GPU só ajuda onde há ganho real (XGBoost com `device="cuda"` na busca de hiperparâmetros, Monte Carlo vetorizado). Para o resto, a CPU do Colab basta.

### Fontes novas: decisão de 2026-12-25
- **Feriados:** fora.
- **Carga do Amazonas (ONS):** não entra no modelo. Serve só para explicar algum evento muito atípico, caso a caso.
- **Nível do Rio Negro (ANA, estação 14990000):** em espera. Vai entrar quando este projeto for ligado ao projeto Rio Negro (previsão da seca), não agora.
- **Focos de queimada (INPE):** baixados e testados (análise, seção 9). Sinal fraco, só em ago–nov e misturado com o calor da semana. Entram como candidata do torneio: focos dos 7 dias até a véspera, a até 150 km.

## 9. Tabela de variáveis (2026-12-25)

`pipeline/montar_features.py` → `data/features/regiao_dia_features.parquet` (+ `dicionario.json`). Uma linha por região × dia; cada coluna só usa o que se saberia na véspera do dia D.

- **Histórico (`hist_*`):** só até D−61 (a ANEEL publica com ~60 dias e a previsão sai em D−1; a primeira versão usava D−60 e a revisão pegou o erro de um dia). Médias de 90 e 365 dias, percentil 90, fração de dias sem queda, mesmo mês do ano anterior.
- **Clima do dia (`wx_*`):** a mesma variável em duas versões, `obs_wx_*` (ERA5, treino) e `d1_wx_*` (previsão da véspera, teste). Só entra o que existe nas duas: chuva (máximo, pico, média dos pontos, espalhamento), anomalia de temperatura e rajada. Umidade e pancada ficam de fora porque a previsão da véspera não as tem. CAPE fica guardado à parte (`arq_cape`, `d1_cape`) para um teste extra.
- **Previsão da véspera antes de 2024-01-19:** apagada por inteiro (antes só existia a temperatura; diário, item 10).
- **Clima já observado (`passado_*`):** chuva de anteontem e dias desde a última chuva forte, até D−2. O ERA5 do dia D−1 inteiro ainda não existe quando se prevê (a primeira versão usava D−1). A queimada continua até D−1: o INPE publica os focos em horas.
- **Queimada (`fogo_7d_z`):** focos a até 150 km de D−7 a D−1, padronizados contra os 365 dias anteriores. Padronizar dentro do ano inteiro olharia o fim do ano.
- **Controle (`ctrl_aleatorio`):** ruído com semente fixa.
- **Vazamento pego pelos testes:** a primeira versão calculava a anomalia de temperatura contra a média de 2017–2023 fixa. O teste de truncamento (montar só com dados até D tem que dar as mesmas variáveis de D) reprovou: um dia de 2021 enxergava 2022–2023. Agora a média é só dos anos anteriores ao de D.
- **Testes:** `tests/test_features.py` (truncamento em 2 datas, estragar os últimos 60 dias, estragar o próprio dia, recálculo por SQL em linhas sorteadas).

## 10. Torneio: primeira rodada (2026-12-25)

- **Regras** (`modelos/avaliacao.py`): treino 2017–2023 com clima observado; validação em dobras anuais 2020–2023; teste fev/2024–out/2026 com a previsão da véspera (também medido com clima observado, para saber o custo do erro da previsão). Todo modelo entrega 7 quantis; nota = pinball médio. Dia de temporal = chuva observada ≥ 20 mm.
- **Participantes já rodados** (`modelos/referencias.py`, `modelos/leves.py`): duas referências (média região × mês; mesmo período do ano anterior), KNN, Tweedie, Random Forest, XGBoost e LightGBM. Parâmetros fixos e moderados; ajuste fino com mesmo orçamento fica para a próxima rodada.
- **Como cada um dá quantis:** XGBoost e LightGBM com perda quantílica; Random Forest com os quantis do alvo em cada folha, média entre árvores; KNN com os quantis dos vizinhos; Tweedie com a média vezes a distribuição empírica de y / ŷ do treino.
- **Registro:** MLflow local em `modelos/mlflow.db`; resultados em `modelos/resultados/*.json`; relatório gerado em `modelos/README.md` (um teste confere que ele é exatamente o gerado).
- **Importância por permutação** (`modelos/importancia.py`): embaralha cada variável e cada grupo no teste; a variável só fica se piorar mais que a coluna aleatória de controle.
- **Redes** (`modelos/redes.py`, `modelos/colab_redes.ipynb`): sequência de 28 dias; dias passados com clima observado, dia D com a fonte do experimento; sem alvo na sequência. Testadas no PC em modo pequeno (quantis crescentes; estragar o clima observado de D em diante e o alvo não muda a previsão; estragar a véspera muda). O modo completo roda no Colab.
- **Clima observado na sequência das redes:** até D−2; a posição de D−1 fica vazia. Mesmo motivo do `passado_*`. Ainda assim o ERA5 sai com ~5 dias; em uso real a fonte seria a estação do INMET, em tempo real.

### Correções depois da revisão independente (2026-12-25)
- **Régua nova:** a referência "nível recente" (quantis de cada região nos 365 dias até D−61) entrou e virou o denominador do ganho. Contra ela, o melhor modelo no teste ganha menos de 1%; contra a média fixa de 2017–2023, o ganho parecia ser de ~15%. Quase todo o ganho antigo era só acompanhar a mudança de patamar das regiões; quatro regiões mudaram de 3× a 60× depois de 2023 (provável remapeamento; a verificar).
- **Escolha pela validação:** o placar passa a ser ordenado pela validação temporal; o teste é só reportado. A importância por permutação passou do teste para as dobras de validação, com 10 repetições.
- **Regra do controle com piso em zero:** embaralhar o controle pode até melhorar o erro; sem o piso, variável sem efeito passava.
- **Coluna aleatória fora do KNN e do Tweedie** (atrapalhava a distância); fica só nas árvores, que é onde a importância é medida.
- **Testes novos:** referência nível recente só lê D−425 … D−61; nenhum modelo lê o alvo ao prever (todos, não só o LightGBM); regra do controle em dados sintéticos (variável que prevê ganha, ruído perde); resultados conferidos pela impressão digital da tabela de variáveis, não pela data do arquivo.
- **Não feito (anotado):** resíduos fora da dobra para os quantis do Tweedie; climatologia separada por fonte para a anomalia de temperatura prevista; bootstrap em blocos de dias para o ganho.

## 11. Investigação das regiões que "mudaram de patamar" (2026-12-25)
Script: `analise/investigar_regioes.py` → `analise/resultados_regioes.json`; afirmações conferidas em `tests/test_regioes.py`.

**Sintoma.** Média diária no teste ÷ média no treino: Distrito Industrial III 60×, João Paulo 48×, Centro 3,1×, Jaraqui 0,17×. As outras 17 regiões ficam entre 0,46× e 1,42×.

**Causa raiz: o mapa alimentador → região, não um problema de energia.** A "região" é o conjunto ANEEL da divisão de 2025, e cada alimentador recebe a região onde mais perdeu luz em 2025–2026. A mesma regra vale para todos os anos. Com isso:
1. **Subestações novas criam regiões do zero.** Os alimentadores da SE Centro (CT-*) aparecem em maio/2020; os da SE João Paulo (JP-*) e da SE "DT" (DT-*) em 1º/nov/2023. Antes disso a região não tem alimentador e fica em zero, o que não quer dizer zero queda. A SE João Paulo consta como subestação nova (138/69/13,8 kV) no plano de investimentos 2022–23 apresentado à SUFRAMA.
2. **A carga migra, e a região de origem "melhora" sem melhorar.** Em nov/2023 as quedas do Jaraqui caem de ~280 para ~110 por mês, no mesmo mês em que João Paulo nasce. JQ-02, JQ-06 e JQ-08 encolhem (o máximo de clientes afetados numa queda vai de milhares para dezenas ou centenas).
3. **Alimentadores aposentados somem da tabela.** Quem deixou de existir antes de 2025 não tem região: 7,3% da luz perdida de 2017 fica fora, e 0% de 2025.
4. **Não são só 4 regiões.** Em 13 das 21 regiões atuais, de 8% a 41% da luz perdida de 2025+ vem de alimentadores que não existiam em 2017.

**Contraprova.** Os 14 conjuntos ANEEL antigos (2017–2024) são áreas de clientes, não de alimentadores. Até 2024 cada linha traz o seu conjunto antigo oficial. Em 2025+ a ANEEL só informa a divisão nova, então cada alimentador reparte a sua luz perdida entre os conjuntos antigos na proporção do que perdeu em cada um em 2024. Com isso, nenhum conjunto tem degrau de 3× a 60×: as razões teste ÷ treino ficam entre 0,68× e 1,69×. Mês a mês, também não há degrau em mai/2020 nem em nov/2023; a exceção é o Distrito Industrial I, que dobra em nov/2023 (conferido pela revisão independente).

**Limites da contraprova (revisão independente, 2026-12-25):**
- **A reconstrução de 2025+ é aproximada.** A pureza do mapa de 2024 é 0,907 (66 dos 333 alimentadores têm menos de 80% da luz num conjunto só), porque uma queda de alimentador atinge vários conjuntos.
- **Retroteste:** o mapa de 2023 aplicado a 2024, onde a resposta é conhecida, erra 5,7% em média por conjunto. O pior é o Distrito Industrial II (0,76×), e 2,0% da luz fica sem conjunto. Esse é o tamanho do erro do alvo em 2025+, comparável aos efeitos que se quer medir.
- **Luz sem conjunto antigo** (alimentadores nascidos depois de 2024): 0,86% em 2025 e 1,28% em 2026, e crescendo.
- **Tira a quebra catastrófica, não a deriva normal.** A cidade inteira muda de regime em 2022: mais linhas, menos clientes por linha e menos luz perdida no total.
- **Depois de 2024 não há total oficial de clientes nem DEC por conjunto antigo.** Não dá para normalizar por cliente nem conferir com o DEC em 2025+.

**Efeito nos modelos (medido).** No teste, a Random Forest ganha 0,9% da régua "nível recente" nas 4 regiões quebradas e os mesmos 0,9% nas 17 estáveis. A régua já acompanha o degrau. Portanto as quebras explicavam o falso ganho de 15% sobre a média fixa, mas **não** explicam o ganho pequeno sobre o nível recente.

**Opções (decisão do usuário):**
- (a) passar a unidade para os 14 conjuntos antigos: sem as quebras de 3× a 60×, e até 2024 nada fica de fora. Em 2025+ o alvo é reconstruído (erro de ~6% por conjunto, ~1% sem conjunto), e o teste precisa ser medido em duas partes: 2024 (rótulo oficial) e 2025+ (reconstruído). A unidade é mais grossa e não bate com a divisão atual;
- (b) manter as 21 regiões e marcar a idade da configuração (dias desde a última entrada ou saída de alimentador), descartando o período sem alimentador;
- (c) modelar por alimentador, com o número de clientes como denominador.

## 12. Dá para modelar por alimentador? (2026-12-25, revisado)
Scripts: `analise/viabilidade_alimentador.py` → `analise/resultados_alimentador.json`. Os números vêm do JSON e são conferidos em `tests/test_regioes.py`. Uma revisão independente recalculou tudo e apontou erros na primeira versão; esta seção já está corrigida.

**O que funciona:**
- **Identidade estável.** Há 380 alimentadores; 223 têm queda em 2017 e em 2026; 330 têm queda em 2026. A troca de nomes de ago/2021 já é unificada.
- **Série densa o bastante.** O alimentador mediano tem queda em ~1/3 dos dias.
- **Tamanho do fio estimável** pela maior queda do ano. A soma por conjunto bate com o total oficial de clientes (correlação 0,96 em log, recalculada pela revisão).

**O que atrapalha:**
- Em **jan–jul/2021** há clientes afetados inflados em parte das linhas, então o tamanho do fio fica errado nesse período.
- O fio cai inteiro poucas vezes por ano, então uma transferência de carga demora a aparecer no tamanho.
- O denominador exato (clientes por circuito) está na BDGD da ANEEL, que não foi baixada.
- **Não há clima local para testar.** O clima da tabela é o mesmo para todas as regiões no mesmo dia (média e máximo de 5 pontos da cidade). Nenhum experimento aqui consegue mostrar se o fio responde ao temporal *do seu bairro*, que seria o principal motivo para descer ao alimentador.

**Teste (mesmas regras; teste 2024-02+ com a previsão da véspera; cada nível contra a sua régua "nível recente"; LightGBM, média de 3 sementes; IC 95% reamostrando meses inteiros):**

| | Ganho com clima | IC 95% | Ganho sem clima | Efeito do clima |
|---|---|---|---|---|
| Região (21, alvo oficial) | −0,26% | [−1,91; +1,44] | −0,82% | +0,56 p.p. |
| Alimentador | +0,35% | [−0,10; +0,84] | +0,29% | +0,06 p.p. |

- Alimentador menos região: IC 95% [−0,66; +1,86] p.p. Os dois intervalos cruzam o zero, e a diferença entre níveis também.
- No alimentador, 57% do erro está em 1% das linhas (na região, 24%): a nota é decidida por poucos eventos extremos.
- A primeira versão comparava −0,55% (região) com +0,15% (alimentador) e usava a AUC de ocorrência como prova de que o clima não ajuda no fio. As duas coisas estavam erradas:
  - a região usava o alvo pelo dia de início, e não o oficial;
  - as linhas do fio iam só até a última queda, o que usa o futuro;
  - tinha uma semente só, sem intervalo;
  - a AUC agregada mede quais fios caem mais, não em quais dias.

**Conclusão:** modelar por alimentador é *possível*, mas o teste não mostra ganho mensurável em nenhum dos dois níveis. A escolha então se decide por custo e qualidade do dado, não por acerto. O alimentador traz 15× mais linhas, tamanho aproximado, o problema de 2021 e nenhum clima local disponível. Recomendação: os 14 conjuntos antigos (seção 11), com os cuidados listados lá. O alimentador só volta à pauta se aparecer clima por bairro (estações ou grade fina) e o denominador da BDGD.

## 13. Unidade dos modelos: os 14 conjuntos antigos (decidido em 2026-12-25)
Decisão do usuário, depois das seções 11 e 12.
- **Tabelas.** `pipeline/montar_analitico.py --unidade conjunto` gera `conjunto_hora` e `conjunto_dia`, e `montar_features.py` gera por padrão `conjunto_dia_features`. As 21 regiões continuam sendo geradas (sem `--unidade`) para o painel e a análise descritiva. Nas duas unidades as colunas se chamam `regiao_cod` e `regiao_nome`, que agora significam código e nome da unidade.
- **Até 2024** vale o conjunto oficial da própria linha. **Em 2025+** cada alimentador reparte a queda entre os conjuntos antigos na proporção da luz que perdeu em cada um em 2024. O alimentador sem linha em 2024 fica de fora: 0,76% da luz em 2025 e 1,26% em 2026, com teste exigindo menos de 2%. Clientes por conjunto só existem até 2024, e a coluna fica vazia depois (não é inventada).
- **Teste em duas partes.** A coluna `rotulo_reconstruido` marca 2025+, e o placar mostra o ganho em 2024 (rótulo oficial) e em 2025+ (rótulo reconstruído), cada um com intervalo de 95% reamostrando meses inteiros. As previsões de teste ficam em `modelos/resultados/previsoes/`.
- **Resultado (`modelos/README.md`).** Na validação, 0 de 5 modelos ficam abaixo da régua "nível recente". No teste, a Random Forest ganha 1,15% [IC −0,3; 2,7]: 1,53% em 2024 e 0,95% em 2025+. Nenhum intervalo fica todo acima de zero. A média fixa do conjunto fica perto da régua, sinal de que a unidade não tem mais quebras de patamar. A conclusão não muda: com o clima da cidade inteira, o histórico explica quase tudo e o clima do dia acrescenta pouco.
- **Reprodutibilidade.** As somas paralelas do DuckDB mudam de ordem a cada execução e, com isso, a 10ª casa decimal. Isso bastou para o LightGBM mudar ~0,5% na validação entre dois builds dos mesmos dados. As tabelas analíticas agora gravam consumidor×hora e as agregações de clima com 6 casas, e dois builds saem idênticos byte a byte (teste em `tests/test_conjuntos.py`). Efeitos colaterais:
  - alguns números da análise exploratória que estavam no limite do arredondamento mudaram 0,01 (ex.: sobrecarga no mês do mesmo ano, de 3,02× para 3,00×);
  - o LightGBM é sensível a mudanças de 10⁻⁶ nos dados, mais um sinal de que diferenças pequenas entre modelos são ruído.

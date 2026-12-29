# Torneio de modelos (unidade: 14 conjuntos ANEEL antigos)

Gerado por `modelos/relatorio.py` a partir de `modelos/resultados/`. Para refazer: `python modelos/rodar.py`, `python modelos/importancia.py` e `python modelos/relatorio.py`.

**Unidade:** os 14 conjuntos ANEEL antigos, e não as 21 regiões de 2025. As regiões quebram a série quando surge uma subestação nova (ver `04-metodologia/metodologia.md` §11 a §13). Até 2024 o conjunto vem oficial na linha da ANEEL; em 2025+ é reconstruído pelo alimentador (erro de ~6% por conjunto no retroteste). Por isso o teste é medido em duas partes.

**Regras iguais para todos:**
- treino de 2017 a 2023 com o clima que aconteceu (ERA5);
- validação em dobras anuais dentro do treino (treina até o ano anterior, valida em 2020, 2021, 2022 e 2023). **A ordem do placar e a escolha de variáveis saem daqui;**
- teste de fev/2024 a out/2026 com a **previsão da véspera**, medido uma vez e só reportado;
- todo modelo entrega 7 quantis da luz perdida por conjunto e dia; a nota é a perda quantílica média (pinball, menor é melhor);
- a régua é a referência **nível recente**: os quantis de cada conjunto nos 365 dias até D−61, o mais novo que a ANEEL já publicou;
- o ganho no teste vem com **intervalo de 95%**, reamostrando meses inteiros (dias vizinhos e conjuntos do mesmo dia não são independentes).

## Placar (ordem pela validação)

| # | Modelo | Ganho na validação | Ganho no teste [IC 95%] | 2024 (rótulo oficial) | 2025+ (rótulo reconstruído) | Ganho em dia de temporal | Cobertura 80% | Tempo |
|---|---|---|---|---|---|---|---|---|
| 1 | Referência: nível recente (régua) | 0,00% | 0,00% [0,0%; 0,0%] | 0,00% [0,0%; 0,0%] | 0,00% [0,0%; 0,0%] | 0,0% | 80% | 1 s |
| 2 | Random Forest | -1,18% | 1,15% [-0,3%; 2,7%] | 1,53% [-0,8%; 3,4%] | 0,95% [-1,1%; 2,8%] | 0,6% | 81% | 26 s |
| 3 | Referência: média fixa do conjunto no mês | -1,52% | -0,91% [-3,7%; 1,6%] | -0,37% [-4,8%; 4,0%] | -1,20% [-4,7%; 1,4%] | -1,2% | 84% | 0 s |
| 4 | KNN (dias análogos) | -1,93% | -0,86% [-2,4%; 0,5%] | -0,29% [-2,3%; 1,4%] | -1,17% [-3,2%; 0,6%] | -2,0% | 81% | 3 s |
| 5 | Regressão Tweedie | -3,29% | -0,08% [-1,5%; 1,3%] | 0,68% [-1,5%; 2,5%] | -0,48% [-2,5%; 1,3%] | -0,4% | 85% | 3 s |
| 6 | LightGBM | -3,38% | -1,04% [-2,9%; 1,0%] | -0,87% [-3,5%; 1,2%] | -1,12% [-3,6%; 1,3%] | -1,7% | 74% | 42 s |
| 7 | XGBoost | -4,86% | -0,14% [-1,8%; 1,5%] | 0,42% [-1,6%; 2,2%] | -0,45% [-2,7%; 1,7%] | -0,1% | 75% | 84 s |
| 8 | Referência: mesmo período do ano anterior | -5,45% | -3,43% [-5,5%; -1,4%] | -2,29% [-5,6%; 1,0%] | -4,05% [-6,7%; -2,1%] | -3,8% | 74% | 10 s |

Ganho = quanto o erro fica menor que o da régua (nível recente). Negativo = pior que a régua.

## O que o placar diz

1. **Nenhum modelo ganha da régua de forma comprovada.** Na validação, 0 de 5 modelos ficam abaixo da régua. No teste, o melhor (Random Forest) ganha 1,15%, mas o intervalo vai de -0,3% a 2,7%. Nenhum intervalo fica todo acima de zero.
2. **Na unidade estável, a média fixa fica perto da régua** (ganho de -0,9% no teste). Nenhum conjunto muda mais de 3× entre treino e teste, ao contrário das regiões de 2025.
3. **Random Forest é o melhor modelo na validação e no teste**, mas na validação perde da régua (-1,18%). Ser o melhor entre modelos que não batem a régua não é ganho.
4. **Dia de temporal:** o melhor no teste ganha 0,6% da régua nesses dias. Prever o dia ruim continua sendo o problema em aberto.
5. **Usar a previsão da véspera no lugar do clima real custa 0,38%** no melhor modelo do teste. Pouco, porque o clima do dia pesa pouco no modelo.
6. **O clima da tabela é o mesmo para todos os conjuntos** (5 pontos da cidade). O modelo não tem como saber que choveu mais num bairro que em outro.

## Quais variáveis contam (permutação nas dobras de validação, Random Forest)

Cada variável é embaralhada 10 vezes em cada dobra de validação; a piora no erro mede quanto o modelo depende dela. Regra: só fica o que piora mais que a coluna aleatória de controle e mais que zero. O teste não é usado nesta escolha.

| Variável ou grupo | Piora no erro | Ganha do controle? |
|---|---|---|
| `grupo_historico` | 267,46 | sim |
| `hist_media_90d` | 21,11 | sim |
| `hist_media_365d` | 15,32 | sim |
| `hist_clima_365d` | 11,33 | sim |
| `grupo_clima_do_dia` | 9,35 | sim |
| `grupo_passado_e_fogo` | 7,44 | sim |
| `grupo_calendario` | 6,76 | sim |
| `cal_doy_sen` | 6,21 | sim |
| `fogo_7d_z` | 4,42 | sim |
| `wx_tmax_anom` | 3,12 | sim |
| `hist_p90_365d` | 2,31 | sim |
| `hist_frac_zero_365d` | 0,76 | sim |
| `passado_chuva_anteontem` | 0,74 | sim |
| `passado_dias_sem_chuva_forte` | 0,71 | sim |
| `wx_chuva_media_pontos` | 0,56 | sim |
| `wx_chuva` | 0,48 | sim |
| `wx_chuva_pico` | 0,39 | sim |
| `wx_chuva_espalhamento` | 0,20 | não |
| `cal_dia_semana` | -0,00 | não |
| `wx_rajada` | -0,03 | não |
| `ctrl_aleatorio` | -0,04 | — |
| `cal_doy_cos` | -0,47 | não |
| `cal_mes` | -1,44 | não |
| `hist_mesmo_mes_ano_ant` | -3,90 | não |

- **O histórico domina:** embaralhar o grupo inteiro piora o erro em 267,5. O clima do dia, em grupo, piora 9,4 (1,3% do erro).
- **Ganham do controle (13):** `hist_media_90d`, `hist_media_365d`, `hist_clima_365d`, `cal_doy_sen`, `fogo_7d_z`, `wx_tmax_anom`, `hist_p90_365d`, `hist_frac_zero_365d`, `passado_chuva_anteontem`, `passado_dias_sem_chuva_forte`, `wx_chuva_media_pontos`, `wx_chuva`, `wx_chuva_pico`.
- **Não ganham (6):** `wx_chuva_espalhamento`, `cal_dia_semana`, `wx_rajada`, `cal_doy_cos`, `cal_mes`, `hist_mesmo_mes_ano_ant`.
- **Ressalva:** os 14 conjuntos dividem o mesmo clima no mesmo dia, e as repetições medem só o ruído do embaralhamento. Variáveis perto do limite não são conclusivas.

## Próximos passos

- clima por bairro (estações do INMET/Cemaden ou grade fina), a única forma de testar se cada conjunto responde ao temporal local;
- ajuste fino com o mesmo orçamento para todos (Optuna), escolhendo pela validação;
- redes RNN, LSTM e GRU no Colab (`modelos/colab_redes.ipynb`), com as mesmas regras e o mesmo placar;
- ensemble das melhores;
- placar no painel.

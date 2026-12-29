# Análise exploratória

O que os dados dizem antes de qualquer modelo. Cada número abaixo sai de `analise/eda.py` e fica gravado em `resultados_eda.json`. Para refazer tudo: `python analise/eda.py`. Os testes em `tests/test_eda.py` recalculam os números principais por outro caminho e conferem se este texto cita os valores gerados.

**O alvo** é a luz perdida (consumidores afetados × horas sem luz) que nasce dentro da rede de Manaus. Ficam fora:
- as causas externas e o alívio de carga pedido pelo sistema (expurgos 7 e 8);
- as interrupções com menos de 3 minutos;
- os registros com fim antes do início.

O filtro é o mesmo de `pipeline/montar_analitico.py`, e um teste garante que os totais batem.

**Período:** 2017 a outubro de 2026, 21 regiões, 3.591 dias.

**Intervalos de confiança:** todos usam bootstrap em blocos de 14 dias seguidos. Dias vizinhos se parecem (a correlação de um dia com o seguinte é 0,31), e sortear dia a dia daria intervalos estreitos demais.

## Resumo

| Hipótese | Veredito | Em uma linha |
|---|---|---|
| **H1** poucas partes da rede concentram as quedas | ✅ confirmada | 20% dos alimentadores respondem por 51% da luz perdida, e os piores tendem a se repetir de um ano para o outro |
| **H2** chuva, rajada e raio derrubam por árvore e raio, não por equipamento | ⚠️ confirmada para a chuva; rajada e raio não | chuva forte quase dobra as quedas por clima (1,9×; 5,1× com a chuva medida na estação). A rajada do ERA5 tem sinal contrário, e raio não há como testar (não existe dado de raio). Equipamento não muda com a chuva do ERA5 (0,97×), mas sobe 1,64× com a chuva da estação |
| **H3** calor aumenta falha de equipamento e sobrecarga | ⚠️ em parte | equipamento não sobe no dia a dia quando se compara dentro do mesmo mês e ano; o que aparece é diferença entre anos e entre estações. **Sobrecarga** sobe 3,0× nos dias secos mais quentes, mas é só 3,2% da luz perdida |
| **H4** a mesma chuva pesa mais em umas regiões | ⚠️ em parte | a piora com chuva forte vai de 1,3× a 3,4× conforme a região, mas os intervalos se sobrepõem: só 7 das 21 regiões têm aumento claro (de 7 a 9, conforme o sorteio do bootstrap) |
| **H5** a troca de controle ainda não mudou o padrão | ⚠️ não refutada | de março a outubro de 2026 a média diária ficou 1,16× a de 2025 (IC 0,91–1,44) e 0,93× a de 2024 (IC 0,67–1,25). Não há sinal de melhora, mas os dados não descartam uma mudança de até ~30% para qualquer lado |

E três achados que não estavam nas hipóteses e mudam o modelo:

1. **A forma de registrar a causa mudou em 2021.**
   - A parte "clima" sobe de 9,8% para 21,4% do total e "equipamento" cai de 67,0% para 39,8%, sem que tenha chovido mais.
   - A coluna `taxonomia` da própria ANEEL troca de "componente" (a peça que quebrou: cabo partido, cruzeta quebrada) para "prodist" (a causa).
2. **O pior período do ano é o fim da seca (setembro e outubro), não a estação chuvosa.** A média chega a 55 mil consumidor×hora por dia em setembro e 53 mil em outubro, contra cerca de 30 mil de abril a julho.
3. **A previsão da véspera guarda só parte do sinal.**
   - A correlação com as quedas por clima é de 0,46 com a chuva medida na estação, 0,33 com a chuva do ERA5 e 0,29 com a previsão.
   - A previsão da véspera só marca chuva forte em 38% dos dias em que a estação mediu chuva forte. Mas o próprio ERA5 também perde a maioria: acerta 41% desses dias.

---

## 0. Como é o alvo

![alvo](figuras/00_alvo_cauda.png)

- 10% dos pares região × dia têm zero. A mediana é de 348 consumidor×hora, a média de 1.752 e o percentil 99 de 20.873. A cauda é longa.
- Na cidade, os 5% piores dias somam 21% de toda a luz perdida, e o 1% pior soma 8%.
- **A memória no tempo é curta.** A correlação entre um dia e o seguinte é de 0,31. Com 7 dias de distância cai para 0,14, e com 60 dias para 0,03.

  Como a ANEEL publica com cerca de 2 meses de atraso, um modelo em uso real só enxerga dados com 60 dias ou mais de idade. Nessa distância quase não há memória. Esse é o primeiro sinal de que as redes com memória (RNN, LSTM, GRU) terão pouca vantagem aqui.

## 1. Estação e tendência

![sazonal](figuras/01_sazonal_tendencia.png)

- **O pico é em setembro e outubro**, os meses mais secos e mais quentes. A correlação entre a chuva do mês e a luz perdida no mês é negativa (−0,44).

  Isso não contradiz a H2. Num mesmo período, dia de chuva forte derruba mais. Mas o que eleva o patamar no fim da seca não é a chuva.
- **O dia da semana quase não importa.** A diferença entre a média do pior e a do melhor dia da semana é de cerca de 10%.
- **Entre os anos**, 2019 foi o pior. De 2022 em diante o patamar fica estável, entre 29 e 34 mil por dia.

## 2. A quebra de 2021 na causa

![quebra](figuras/02_quebra_2021.png)

| | 2017–2020 | 2021–2026 |
|---|---|---|
| parte "clima" | 9,8% | 21,4% |
| parte "equipamento" | 67,0% | 39,8% |
| chuva média anual (ERA5) | ~3.530 mm | ~3.360 mm (2021–2025, anos completos) |

- **A evidência mais forte é a própria coluna `taxonomia` da ANEEL.** Até 2020 o registro descreve o componente que falhou (cabo partido, jumper partido, cruzeta quebrada), não o motivo. De 2021 em diante segue a lista de causas do PRODIST. Além disso, choveu menos no segundo período e, mesmo assim, "clima" dobrou.
- **Nem toda a parte perdida por "equipamento" virou "clima".** "Outras" também sobe, de ~15% para ~27%. A conclusão segura é que a categoria antiga não é comparável com a nova. Não dá para dizer exatamente para onde foi cada queda.

**Consequência:**
- O alvo total (`ch_interno`) não é afetado, porque a soma não muda, e pode usar 2017–2026.
- Qualquer modelo que use a causa, como um alvo só de clima, só pode começar em 2021.

## 3. H1: concentração em poucos alimentadores

![h1](figuras/03_h1_concentracao.png)

- **De 2021 a 2026**, 20% dos 334 alimentadores respondem por 51,4% da luz perdida (índice de Gini 0,50).
- **Descontando o tamanho**, a concentração cai, mas continua: 44,6%.

  O tamanho de cada alimentador é estimado pelo maior número de consumidores que ele derrubou numa só queda. Essa estimativa tende a ser baixa para os alimentadores com poucas quedas, o que empurra o 44,6% para baixo. É um limite inferior, não o valor exato.
- **Os piores se repetem.** Dos 20% piores de um ano, de 42% a 66% continuam entre os 20% piores no ano seguinte (o acaso daria 20%). A correlação entre anos fica entre 0,65 e 0,85.

  Isso vem subindo desde 2021. O valor de 2026 compara janeiro a outubro com o ano inteiro de 2025.

**Para o modelo:** o que se repete é **quem** é pior, não **quando**. O histórico de cada região e alimentador (com 60 dias ou mais de atraso) ajuda a dizer o patamar de cada um. Não ajuda a prever o dia ruim, porque a memória no tempo é curta (seção 0).

## 4. H2: a chuva pesa sobre as causas de clima

![h2](figuras/04_h2_chuva_por_causa.png)

**Período:** de 2021 em diante, 2.130 dias, comparando dias de chuva forte (≥ 20 mm) com dias secos (< 5 mm).

**Contagem:** as quedas são contadas pelo dia em que começam. A seção 6 e a seção 8 usam a tabela região × dia, em que a queda que atravessa a meia-noite é dividida entre os dias. Cada seção é coerente consigo mesma.

| Grupo de causa | Dia forte vs dia seco | IC 95% | Com a chuva da estação INMET |
|---|---|---|---|
| clima (árvore, raio, vento…) | **1,90×** | 1,51–2,46 | **5,11×** (3,87–6,88) |
| equipamento | 0,97× | 0,81–1,15 | 1,64× (1,42–1,90) |
| sobrecarga | 0,70× | 0,46–1,03 | |
| programada | 0,66× | 0,52–0,84 | |

- **Mais chuva, mais queda por clima.** A média sobe de 5,1 mil (dia seco) para 15,1 mil (dia com mais de 50 mm).
- **Com a chuva medida no chão, o efeito é muito maior.** A grade do ERA5 suaviza os temporais locais. A comparação usa os mesmos dias: a estação cobre 2.127 dos 2.130.
- **A manutenção programada cai em dia de chuva:** 0,66× nos dias com 20 mm ou mais, e pela metade nos dias com mais de 50 mm. Os dados não dizem se ela foi adiada ou cancelada.
- **A sobrecarga não muda de forma clara** (o intervalo inclui 1).
- **Pela estação INMET, equipamento também sobe com chuva forte (1,64×).** Parte das quedas de chuva pode estar sendo registrada como "equipamento", mesmo depois de 2021.
- **O que a H2 previa e não deu para confirmar:** a rajada do ERA5 tem sinal contrário (seção 8). Raio não pode ser testado: a variável de raio da previsão vem 100% vazia em Manaus (diário dos dados, item 9).
- **Como a chuva é medida:** "20 mm" aqui é a soma, nas 24 horas, da maior chuva horária entre os 5 pontos da cidade. Esse valor fica acima do total de qualquer ponto isolado, então não equivale a 20 mm numa estação.

## 5. H3: calor, falha de equipamento e sobrecarga

![h3 estação](figuras/09_h3_estacao.png)

**Escala da estação (2021–2025)**
- Equipamento sobe de 13,4 mil por dia (jan–abr, 29,9 °C) para 18,3 mil (set–out, 33,6 °C), ou seja, 1,36×.
- As quedas por equipamento passam a durar mais: de 2,87 h para 4,29 h em média.
- Mas agosto (33,2 °C) fica em 12,3 mil, no patamar normal. A correlação mês a mês entre temperatura e equipamento é de só 0,11.

![h3 dia a dia](figuras/05_h3_calor.png)

**Escala do dia: três versões, da mais ingênua para a mais controlada**

A primeira versão compara cada dia com a média do mesmo mês em todos os anos. Ela é atrapalhada pela chuva: os dias "mais frios" são os mais chuvosos. A chuva média por quintil de temperatura é de 17,7 / 13,0 / 7,5 / 5,4 / 2,6 mm. A segunda e a terceira versões olham só os dias secos, e a terceira compara dentro do mesmo mês do mesmo ano.

| Grupo | No mês, todos os dias | No mês, dias secos | No mês do mesmo ano, dias secos |
|---|---|---|---|
| equipamento | 1,06× (0,92–1,25) | 1,54× (1,26–1,98) | 1,07× (0,85–1,38) |
| sobrecarga | 1,07× (0,74–1,60) | 1,32× (0,73–2,37) | **3,00× (1,72–4,92)** |
| clima | 0,57× (0,33–1,04) | 0,50× (0,32–0,77) | 0,46× (0,32–0,70) |

Cada número é o quintil mais quente dividido pelo mais frio.

- **Equipamento:** o 1,54× dos dias secos some quando a comparação é feita dentro do mesmo ano (1,07×). O efeito do calor sobre equipamento é **entre anos** (anos quentes, como 2024, também foram anos ruins), não de um dia para o outro.
- **Sobrecarga:** sobe nos dias mais quentes que o normal do próprio mês e ano.
  - O resultado se mantém sem os 5 piores dias de cada lado (2,39×).
  - Aparece também no número de ocorrências por dia, que vai de 4,79 para 7,45.
  - Ressalva 1: a sobrecarga é só 3,2% da luz perdida.
  - Ressalva 2: esta tabela tem 9 comparações sem correção. É um sinal a confirmar no modelo, não uma conclusão.
- **Veredito: em parte.** O calor do dia pesa sobre a sobrecarga. Sobre equipamento, o que se vê é diferença entre anos e entre estações, e agosto mostra que o calor sozinho não explica o pico de setembro e outubro. Outras explicações possíveis, ainda não testadas:
  - pico de consumo;
  - fumaça das queimadas;
  - os primeiros temporais depois da seca;
  - equipes sobrecarregadas.

  O furto não pode ser testado com estes dados.

**Para o modelo:** o mês, ou a época do ano, entra como variável obrigatória. A anomalia de temperatura do dia entra como candidata, por causa da sobrecarga.

## 6. H4: vulnerabilidade de cada região

![h4](figuras/06_h4_regioes.png)

- Num dia de chuva forte, as quedas por clima de cada região se multiplicam de 1,3× (Cachoeirinha) a 3,4× (Compensa) em relação aos dias secos.
- **Só 7 das 21 regiões têm um aumento claro** (o intervalo de 95% fica todo acima de 1).

  Esse número varia de 7 a 9 conforme a semente do sorteio. Também não há correção para 21 comparações ao mesmo tempo. Por isso o certo é falar em "algumas regiões", não cravar quais.
- **Limite 1:** com cerca de 270 dias de chuva forte desde 2021, os intervalos se sobrepõem. Não dá para cravar o ranking de vulnerabilidade.
- **Limite 2:** a chuva é a mesma para a cidade toda, porque o ERA5 cobre Manaus com apenas 2 células. Parte da diferença entre regiões pode ser chuva local diferente.
- **Limite 3:** comparar horas por consumidor entre regiões não é confiável. O número de consumidores de 2025 é o do conjunto da ANEEL, e ele não casa exatamente com os alimentadores atribuídos a cada região. Por exemplo, Jaraqui sairia pior que João Paulo, ao contrário do DEC oficial. Por isso a medida usada é a razão, que não depende desse denominador.

**Para o modelo:** a região entra como variável, e o efeito da chuva pode variar por região. Árvores capturam essa interação sozinhas.

## 7. H5: a troca de controle

![h5](figuras/07_h5_troca_controle.png)

As fontes divergem sobre a data (10/03 ou 10/04/2026), por isso os dois cortes foram testados. A comparação é sempre entre os mesmos dias do calendário em cada ano.

| A partir de 10/03 | 2024 | 2025 | 2026 |
|---|---|---|---|
| média por dia | 36,1 mil | 28,8 mil | **33,4 mil** |
| média nos dias secos | 33,8 mil | 25,9 mil | **34,6 mil** |
| dias de chuva forte | 26 | 19 | 28 |

| Razão de 2026 | a partir de 10/03 | a partir de 10/04 |
|---|---|---|
| sobre 2025 | 1,16× (0,91–1,44) | 1,20× (0,90–1,51) |
| sobre 2024 | 0,93× (0,67–1,25) | 0,97× (0,66–1,38) |

- **Não há sinal de melhora até outubro de 2026.** A média de 2026 ficou acima de 2025, inclusive nos dias secos.
- **Mas é um resultado nulo com intervalo largo.** A média mensal varia muito de um ano para outro. Os dados não descartam uma mudança de até ~30% para qualquer lado.
- **Veredito: não refutada,** em vez de "confirmada". Isso era o esperado: os investimentos levam anos.

**Para o modelo:** não é preciso marcar uma quebra em 2026. Mas o período de teste (2024–2026) tem patamares diferentes de um ano para outro, e a avaliação deve mostrar o erro ano a ano.

## 8. Quanto sinal sobra com a previsão da véspera

![sinal](figuras/08_sinal_previsao.png)

**Correlação com as quedas por clima no dia, de 2024-01-19 em diante:**

| Fonte | Correlação |
|---|---|
| chuva medida na estação (INMET) | 0,46 |
| chuva observada (ERA5) | 0,33 |
| **chuva prevista na véspera** | **0,29** |
| rajada observada (ERA5) | −0,11 |

**As grades contra a estação A101:** 1.002 dias desde fevereiro de 2024. "Pega dia forte" = dos 114 dias com mais de 20 mm na estação, em quantos a fonte também marcou mais de 20 mm.

| Fonte | Correlação da chuva | Pega dia forte |
|---|---|---|
| ERA5 | 0,43 | 41% |
| previsão arquivada | 0,45 | 54% |
| previsão da véspera | 0,40 | 38% |

- **O teto vem do céu.** Nenhuma grade vê bem o temporal local. A previsão da véspera perde só um pouco mais que a grade "observada".
- **A rajada do ERA5 tem sinal contrário.** Ela é maior na estação seca, quando o vento médio é mais forte, e não capta a rajada do temporal local. Não deve entrar como está.
- **Desde quando cada variável candidata existe:**
  - chuva do ERA5: desde 2017;
  - CAPE (energia para tempestade) da previsão arquivada: desde 22/03/2021;
  - CAPE, rajada e chuva da previsão da véspera: desde 19/01/2024.

  O ERA5 "observado" não tem CAPE. Por isso o CAPE não pode seguir o esquema "treina com observado, testa com previsto".

## 9. Queimadas: explicam algo além da estação?

![queimadas](figuras/10_queimadas.png)

**Dado:** focos do INPE vistos pelo satélite de referência (AQUA, passagem da tarde). Para cada dia conta os focos dos **7 dias anteriores**, sem o próprio dia, que é o que se saberia na véspera.

**Cuidado com a régua entre anos:** a órbita do Aqua derivou. A passagem média em Manaus foi de 13,5 h (2017–2021) para 14,2 h em 2024 e 15,7 h em 2026. Mais perto do pico diário do fogo, a contagem tende a subir sem que haja mais fogo. Por isso só valem comparações dentro do mesmo mês.

- **Fogo e quedas sobem juntos em set–out.** Somando 2017–2026, setembro tem 4.556 focos a até 150 km, contra 55 em abril. Sem controle nenhum, a correlação com a luz perdida é de 0,23.
- **Quase tudo isso é a estação.** Comparando dentro do mesmo mês do mesmo ano, a correlação cai para 0,06.
- **Entre os anos, os dados não mostram relação, mas também não descartam** (−0,12 em set–out, com só 10 anos e a régua mudando por causa da deriva). Exemplo: 2023 teve 1.700 focos a até 150 km em set–out, o ano da fumaça em Manaus, e a média ficou em 49,9 mil por dia. 2019 teve 317 focos e foi o pior set–out, com 92,4 mil.
- **Na temporada de fogo sobra um sinal pequeno.** De agosto a novembro, dentro do mesmo mês, a semana com mais fogo tem **1,39×** a luz perdida da semana com menos fogo (IC 1,15–1,67).
  - Ele resiste a descontar a chuva da semana, a chuva do dia e o calor da semana: coeficiente 0,10 (IC 0,01–0,21).
  - Mas fogo e calor da semana andam juntos (correlação de 0,72 dentro do mês). O calor tem coeficiente parecido (0,10). **Não dá para dizer se é o fogo ou a semana quente.**
  - Por causa, o sinal aparece mais em equipamento (0,09, sem intervalo) e quase nada em clima (−0,02). Como equipamento é justamente a causa ligada ao calor, isso combina tanto com efeito do fogo quanto com efeito da semana quente.
  - Raio, janela de ago–nov e uso de dias secos foram escolhidos olhando os dados. O intervalo de 1,15–1,67 também junta meses de anos diferentes nos blocos do bootstrap; reamostrando meses inteiros ele fica mais estreito (o reportado é o mais cauteloso).

**Veredito:** ⚠️ dentro do mês, o sinal é pequeno e misturado com o calor. No pico de set–out, não dá para separar o fogo da estação: os dois sobem juntos, e comparar dentro do mês tira, por construção, qualquer efeito do fogo na escala de meses.

**Para o modelo:** entra como candidata, com os focos dos 7 dias até a véspera a até 150 km, **padronizados dentro de cada ano** por causa da deriva. Fica só se ganhar da coluna aleatória de controle no torneio.

---

## Decisões para o modelo

1. **Alvo principal:**
   - prever a luz perdida total (`ch_interno`) por região e dia, com quantis, usando todo o período de 2017 a 2026;
   - derivar dele a probabilidade de "dia ruim".
2. **Alvo secundário:** um modelo só para quedas por clima (`ch_clima`), treinado de 2021 em diante por causa da quebra na causa. Ele serve para medir o quanto a previsão do tempo ajuda.
3. **Variáveis obrigatórias:**
   - região;
   - mês ou época do ano;
   - nível histórico da região e dos alimentadores, com 60 dias ou mais de atraso;
   - chuva prevista na véspera (no treino, a chuva observada).
4. **Candidatas, que entram no torneio e ficam só se ganharem de uma coluna aleatória de controle:**
   - CAPE, só de 2021 em diante;
   - rajada prevista, só de 2024 em diante;
   - umidade;
   - diferença de chuva entre os 5 pontos;
   - pancada (chuva convectiva);
   - dias desde a última chuva forte;
   - anomalia de temperatura do dia;
   - focos de queimada dos 7 dias até a véspera, a até 150 km, padronizados dentro de cada ano (seção 9: sinal fraco, só em ago–nov).

   Feriados ficaram de fora por decisão do projeto: o dia da semana já pesa pouco (~10%).

   Ficam fora a rajada do ERA5 crua e as variáveis de memória curta (ontem, semana passada), que não existem em uso real por causa do atraso da ANEEL.
5. **Treino com clima observado e teste com previsão:** a diferença de qualidade entre os dois precisa entrar na avaliação (0,33 contra 0,29, e 0,46 na estação). Um teste extra treina e testa só com previsão, de 2024 em diante, para medir quanto se perde.
6. **O que a análise diz sobre o torneio:**
   - a memória curta, inacessível por causa do atraso, e os dados em tabela favorecem árvores e modelos estatísticos;
   - as redes com memória entram mesmo assim, para medir isso de verdade;
   - o KNN deve sofrer com a cauda longa e com o peso do mês.
7. **Avaliação:** separar o erro por ano (os patamares mudam), por época (set–out à parte) e por tipo de dia (chuva forte à parte).

# Proposta: uma ferramenta de apoio, não a solução

O projeto **não resolve** as quedas de energia. Isso depende de obra, investimento e fiscalização. O que ele faz é **dar visibilidade e antecipação**: mostra onde e por que a luz cai e estima, com a previsão do tempo, o risco dos próximos dias em cada região. Sempre com margem de erro, nunca como certeza.

## O que entrega

1. **Diagnóstico (perguntas 1, 2 e 4 da problemática).** Mapa e ranking das regiões e alimentadores, causas, horários, tendência e o antes e o depois da troca de controle. Atualizado sempre que a ANEEL publica dado novo.
2. **Risco dos próximos dias (pergunta 3).** Para cada região, uma faixa de risco do tipo:
   ```
   Cachoeira Grande — amanhã (chuva forte e rajadas previstas)
   Risco de queda relevante: 62%  (faixa provável: 45%–78%)
   Por quê: rajada prevista acima de 50 km/h + região historicamente sensível a vento
   ```
3. **Placar honesto.** Quando o dado real chega da ANEEL, o sistema compara o que previu com o que aconteceu e publica o acerto. Se o modelo não ganhar da regra simples ("vai ser como a média do mês"), o painel diz isso.

## Para quem serve

- **Morador e comércio:** se preparar (geladeira, nobreak, máquina parada) em dia de risco alto.
- **Imprensa, Procon e órgãos públicos:** acompanhar com números se a rede melhora.
- **Quem avalia o projeto (o público real do portfólio):** ver um pipeline de dados e ML completo, validado e medido, com um problema real.

## O que não é

- Não é previsão oficial nem substitui a distribuidora.
- Não promete acertar cada queda. O valor está na faixa de risco e na honestidade sobre o erro.
- Não usa dado privado. Tudo vem de fonte aberta e reproduzível.

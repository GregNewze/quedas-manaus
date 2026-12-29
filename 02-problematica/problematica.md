# Problemática

## O problema

Em 2025, quem é atendido pela distribuidora do Amazonas ficou em média **40 horas sem luz** e teve **25 quedas**. A média do Brasil foi de 9,3 horas. Entre 2024 e 2025 as quedas ficaram mais frequentes e mais longas, segundo a fiscalização da ANEEL. A causa é estrutural: rede velha e sobrecarregada, o 2º maior índice de furto de energia do país e anos de crise financeira. Em 2026 a distribuidora mudou de dono, com a promessa de investir R$ 5,5 bilhões até 2031. (Provas em [../01-fundamento/fundamentacao.md](../01-fundamento/fundamentacao.md).)

**Ninguém hoje mostra, com dado aberto, onde e por que a luz cai em Manaus, nem quando ela tende a cair.** O morador só descobre na hora. A ANEEL publica cada queda, mas com uns dois meses de atraso e num arquivo que quase ninguém abre.

## Perguntas que o projeto responde

1. **Onde e por quê?** Quais regiões e alimentadores concentram as quedas, e de quais causas (equipamento, árvore, clima, manutenção).
2. **Quanto o clima pesa?** Que parte das quedas acompanha chuva, vento, raio e calor, e que parte não tem nada a ver com o tempo.
3. **Dá para antecipar?** Com a previsão do tempo de 1 a 3 dias, o risco de cada região pode ser estimado melhor do que "a média de sempre"?
4. **Mudou com o novo dono?** O padrão das quedas mudou depois da troca de controle em 2026?

## Hipóteses (a testar, não a provar a qualquer custo)

- **H1:** as quedas se concentram em poucos alimentadores, ou seja, a maior parte do tempo sem luz vem de uma pequena parte da rede.
- **H2:** chuva forte, rajada de vento e raio aumentam as quedas por árvore e por descarga, mas explicam pouco das quedas por falha de equipamento.
- **H3:** calor e consumo alto aumentam as quedas por equipamento e sobrecarga, talvez por causa do furto que sobrecarrega a rede.
- **H4:** a mesma chuva derruba umas regiões muito mais do que outras, porque a vulnerabilidade é local.
- **H5:** a troca de controle ainda não mudou o padrão de forma mensurável em 2026. É cedo, e o investimento leva anos.

Se uma hipótese cair, o resultado entra no projeto do mesmo jeito. Mostrar que algo **não** funciona também é achado.

## Fora do escopo

- **Apagões da transmissão** (como o de 26/11/2026, nas linhas de 500 kV). São outra rede e outro responsável. Eles entram marcados e separados, não misturados no modelo.
- **Apontar culpados.** O projeto mede, não acusa.
- **Interior do Amazonas.** O foco é Manaus, onde está o volume de dados. O interior pode vir depois.
- **Previsão oficial.** É um estudo aberto, e vai deixar isso claro.

# Comparador bairro × bairro — design (curto)

Data: 2027-01-02 · Aprovado pelo usuário ("desde que seja visualmente fácil de entender").

## Por quê
Qualquer pessoa de Manaus quer tirar a dúvida "meu bairro é pior que o outro?" sem saber estatística.
O comparador também deixa o site mais dinâmico e fácil de compartilhar.

## Objetivo principal: fácil de entender só de olhar
- A resposta vem primeiro e em palavras simples: "Tarumã tem cerca de 3× mais quedas que Compensa".
  Os números e o gráfico ficam embaixo, para quem quiser.
- Cada bairro tem uma cor fixa: azul #548CFF para o primeiro e preto #050505 para o segundo.
  A mesma cor aparece no título, na barra e na linha do gráfico.
- Barras de tamanho proporcional mostram a diferença sem precisar ler número.
- Nada de jargão: sem "Spearman", "IC" nem "p10" na tela. A incerteza aparece como frase
  ("a diferença é pequena e pode ser acaso do ano").
- No celular, os dois bairros ficam um embaixo do outro e a frase-resposta continua no topo.
- Critério de pronto: o agente critico-cego-design olha as capturas sem saber a intenção e entende
  qual bairro é pior e por quanto.

## Fora do escopo agora
- A curva "quando volta" ("estou sem luz há X horas"), o mapa com controle de mês e o horário
  das quedas: ficam para depois, um por vez.
- Comparar mais de dois bairros.
- Comparar cidades.

## Regras que não mudam
- Nada sai do navegador da pessoa. O comparador usa só `bairros.js`, que já está no site.
- O visual continua branco, preto e azul, com o GSAP que já existe. A CSP do `vercel.json` é
  regenerada por `pipeline/seguranca_site.py` se algum `<script>` embutido mudar.
- Os números mostrados são os que já estão no ar: estimativa "perfil" e os valores oficiais
  2024/2025 da BDGD.

## Jeitos considerados
- **A. Botão "Comparar com outro bairro" no resultado.** Aproveita quem já buscou o próprio bairro.
- **B. Aba "Comparar".** Mais fácil de achar.
- **C. Página separada.** Seria um segundo site para manter. Descartada.
- **Escolha (minha, com o aval do usuário):** A + B abrindo o mesmo comparador. A aba já vem com o
  bairro buscado no primeiro campo.

## Como funciona
- **Entrada:** dois campos com a mesma busca de hoje (nome, endereço, CEP ou localização).
- **Topo:** a frase-resposta. Logo abaixo, as duas chances por dia em destaque, cada uma com a sua
  barra proporcional.
- **Detalhes:** quedas por ano, horas sem luz por ano e a parcela de casas sem nenhuma queda no ano,
  lado a lado, com o maior valor marcado.
- **Mês a mês:** os dois bairros em linhas no mesmo gráfico, com botão para alternar 2024/2025.
- **Frase de confiança:** calculada no pipeline (`exportar_bairros.py`) com 2023→2024 e 2024→2025.
  Os pares de bairros são agrupados pelo tamanho da razão; para cada grupo guardamos a fração dos pares
  em que o bairro pior continuou pior no ano seguinte. No site:
  - se essa fração for ≥ 80% e as faixas prováveis não se sobrepuserem muito: "diferenças desse tamanho
    se repetiram no ano seguinte em N de cada 10 casos";
  - caso contrário: "a diferença é pequena e pode ser acaso do ano".
  Os limites exatos (grupos de razão, 80%, sobreposição) são decisão do construtor e precisam de teste.
- **Link:** `#<bairro-a>/<bairro-b>`, com nomes sem acento, abre a comparação direto. O `#bairro`
  simples continua funcionando como hoje.
- **Compartilhar:** usa o compartilhamento nativo do celular (`navigator.share`) e, onde não houver,
  copia o link.
- **Zona rural:** entra como qualquer outro bairro, mas sem a frase de confiança se faltar o perfil.

## Testes
- A conta de confiança é conferida com números feitos à mão e com os dados reais (tabela no teste).
- O formato do link `#a/b`: ida e volta, acentos, bairro inexistente e um único bairro.
- Página: nada vaza de 320 a 1440 px; a frase-resposta fica visível sem rolar no celular.
- A suíte inteira e a CI continuam verdes.

## Fica com o construtor
Microtextos exatos, animação de entrada das barras e onde o botão fica no cartão do resultado.

# Diário dos dados (o que a validação encontrou)

Registro dos problemas achados nos dados brutos e da decisão tomada para cada um. Cada item vira uma regra de validação no pipeline.

## Base de interrupções da ANEEL, 2017–2026 (baixada em 24/12/2026)

10 arquivos Parquet, 2,2 GB, todos com sha256 em `data/bruto/aneel/interrupcoes/manifest.json`. O portal deu erro 502 duas vezes durante o download, e o script agora tenta de novo com espera crescente.

### 1. O arquivo de 2025 está duplicado: cada linha aparece duas vezes ⚠️
- **Brasil inteiro:** 19.424.656 linhas, mas só 9.694.184 distintas (50,1% de duplicatas exatas).
- **Amazonas:** 325.746 linhas, 162.873 distintas.
- **Efeito se ninguém perceber:** as quedas de Manaus "dobram" em 2025 (~11–12 mil registros por mês, contra ~5–6 mil em 2024 e em 2026) e voltam ao normal em 2026. Isso pareceria uma piora enorme seguida de uma melhora milagrosa logo depois da troca de controle. É exatamente o tipo de conclusão falsa que este projeto precisa evitar.
- **Decisão:** remover as duplicatas exatas (`DISTINCT` em todas as colunas). **Regra de validação:** acima de 1% de linhas duplicadas exatas, o pipeline para e avisa.
- **Confirmado que é erro** (ver [../evidencias/2025-arquivo-duplicado/README.md](../evidencias/2025-arquivo-duplicado/README.md)): o erro está também no CSV original, e só a versão sem duplicatas reproduz o DEC/FEC oficial (40,44 h / 25,09). Não há aviso da ANEEL; um projeto independente achou o mesmo em 19/12/2026, mas não reportou.
- **A fazer:** avisar a ANEEL (monitoramento.sfe@aneel.gov.br), só com a autorização do dono do projeto.

### 2. Em 2020 há 7,2% de duplicatas exatas no Amazonas, e também é erro ✔
Nos outros anos fica em ~0%. Teste com o DEC oficial por conjunto: **como publicado, 0 de 14 conjuntos batem; sem duplicatas, 14 de 14.** Removidas pela mesma regra.

### 2b. O arquivo oficial de DEC/FEC também tem linhas repetidas ⚠️
Os indicadores de continuidade (baixados em 24/12/2026, gerados em 05/12/2026) têm o mesmo defeito: 2010–2019 com 14,1 mi linhas e 8,6 mi distintas; 2020–2029 com 8,8 mi e 5,3 mi. Cada valor mensal aparece duas vezes, e quem soma os meses sem perceber **dobra o DEC oficial**. Nenhum par repetido tem valores diferentes (0 conflitos), então `DISTINCT` resolve.

### 2c. Validação contra o oficial ✅
`pipeline/validar_dec.py` recalcula o DEC de cada conjunto de Manaus em cada ano a partir das nossas interrupções padronizadas e compara com o DEC oficial: **152 de 154 conjunto×ano dentro de 2%** (14 conjuntos × 8 anos + 21 × 2) (diferença mediana ≈ 0%). Os 2 fora ficam em 2017, com 2,6%. Isso prova, de uma vez, que a deduplicação, o recorte de Manaus e a regra de cálculo estão certos.

### 3. Três formatos de dados em dez anos
| Período | Formato | Região | Município | Causa |
|---|---|---|---|---|
| 2017–2024 | antigo | `IdeConjuntoUnidadeConsumidora` | não tem | `DscFatoGeradorInterrupcao`, texto livre em vários estilos |
| 2025 | antigo | idem, mas com os códigos novos | não tem | `INTERNA;PROGRAMADA;MANUTENÇAO;CORRETIVA` (4 níveis separados por `;`) |
| 2026 | novo | `CodConjUnidadeConsumidora` | `CodMunicipioIBGE` | 4 colunas: origem, tipo, causa, detalhe |

**Decisão:** uma camada de padronização transforma os três formatos num só esquema, com uma tabela de tradução das causas para categorias comuns.

### 4. As regiões (conjuntos) foram redesenhadas em 2025
- **2017–2024:** 19 conjuntos no Amazonas; 14 em Manaus (códigos 13002–13014 e 15798–15800). Exemplo: Mauá, que depois some.
- **2025 em diante:** 30 conjuntos no Amazonas; 21 em Manaus (códigos 17366–17393). Os nomes mudam: aparecem João Paulo, Cachoeira Grande, Mutirão…
- Alguns conjuntos do interior (Rio Preto da Eva, Baixo Solimões) registram algumas quedas com código IBGE de Manaus. Ficam de fora, porque são parte mínima.
- **Decisão:** a região não serve como unidade da série longa. Ver o item 5.

### 5. Os alimentadores são a ponte estável ✅
- O código do alimentador (ex.: `AJPDJ2-02`, onde JP = João Paulo) é o mesmo em 2024, 2025 e 2026: dos 347 alimentadores de Manaus em 2024, 342 continuam em 2025.
- **Mas em 2026 aparecem dois estilos de código para alimentadores parecidos:** `AREDJ2-10` e `RE-10`, `AJPDJ2-04` e `JP-04`. O código unifica os dois estilos como `RE-10`, `JP-04` (premissa: mesmo circuito; evidência = mesma sigla, mesmo número, mesmo conjunto).
- **Decisão:** cada alimentador vai para a região nova (2025+) que concentra mais consumidor×hora dele, e essa regra vale em **todos os anos**, inclusive 2025+. Com isso a série 2017–2026 fica comparável. Revisão de 2026-12-25: antes, 2025+ usava o conjunto real da linha, o que quebrava a série justo no período de teste. 109 de 334 alimentadores atendem mais de um conjunto, e ~5% do consumidor×hora cai fora da região principal. A pureza de cada alimentador fica em `data/padronizado/mapa_alimentador_regiao_manaus.csv`.

### 6. Uma ordem de interrupção atinge vários alimentadores
Uma mesma `NumOrdemInterrupcao` aparece em linhas de alimentadores e regiões diferentes, com início e fim iguais. A linha representa **(evento × alimentador afetado)**, não um evento. Contar linhas como "quedas" infla o número. **Decisão:** separar "eventos" (ordens distintas) de "alimentador × evento", e usar consumidor × hora como medida principal.

### 6b. Taxonomia de causas muda em 2020–2021
Até 2020 a causa diz **o que quebrou** (cabo partido, cruzeta quebrada); a partir de 2021 segue o PRODIST e diz **por quê** (árvore, vento, raio, sobrecarga). A coluna `taxonomia` marca qual estilo cada linha usa. **Consequência:** modelos por causa ligada ao clima (vegetação, vento, raio) usam só 2021+; o total de quedas usa a série inteira. A tabela de tradução fica em `pipeline/referencias/causas_regras.csv` (462 textos distintos, 99,98% classificados).

### 6c. Os "dias críticos" ficam no estudo
O DEC oficial **expurga** as quedas em "dia crítico" (dias com quedas muito acima do normal, típicos de temporal). Para a meta regulatória faz sentido; para nós, são justamente os dias que o clima explica. Ficam no dado com a marca `expurgado`, e o alvo do modelo vai incluí-los.

### 6d. Registros com zero consumidores afetados
1.163 linhas (só de 2017–2019) com 0 consumidores afetados. Ficam marcadas (`fl_zero_afetados`) e não pesam no DEC.

### 7. Já sabido, a validar na padronização
- acentos corrompidos em alguns textos;
- quedas de mais de 72 horas;
- registros de 1 consumidor (ramal de serviço, uma casa só) dominam a contagem, mas não o impacto.

---

## Clima (baixado em 2026-12-25)

### 8. ERA5 é completo, mas grosso: Manaus inteira cabe em 2 células ✅
- 2017 até 6 dias atrás, 5 pontos, **zero nulos** em todas as 12 variáveis.
- A grade é de 0,25° (~28 km). Os 5 pontos caem em só **2 células** (-3,25/-60,0 e -3,0/-60,0).
- Isso confirma a decisão de começar com **um clima só para a cidade**. Clima por região com ERA5 seria precisão falsa.

### 9. Previsão arquivada: CAPE sim, raio não
- Grade bem mais fina (~7 km): os 5 pontos caem em **5 células diferentes**. Se algum dia usarmos clima por região, é daqui que ele vem.
- `cape` existe desde 2021. Há 1.940 horas faltando no começo de 2021.
- `lightning_potential` vem **100% nulo** em Manaus, em todos os anos: o modelo que calcula essa variável não cobre a região. **Variável descartada.**
- `precipitation_probability` só existe a partir de meados de 2024. Não serve para o treino histórico.

### 10. "O que a previsão dizia 1–2 dias antes" só existe a partir de 2024 ⚠️
- 2022 e 2023 vêm vazios em tudo, menos na temperatura. Os arquivos ficam guardados como prova. Em 2024 faltam ~460 horas (o começo do ano); 2025 está completo.
- **Consequência para a validação:** o teste "honesto" usa a previsão que existia de verdade no dia. Ele só cobre **2024 em diante**, cerca de 2 anos.
- Plano: **treinar com o clima observado (ERA5, 2017+)** e **testar com o clima previsto (2024+)**. A diferença de desempenho entre os dois mostra quanto o modelo perde com o erro da previsão. Esse número vai no relatório.

### 11. INMET A101 (Manaus): a "verdade de chão" ✅
- Uma estação automática por ano, 2017 a nov/2026. A S103 (CRMN) só existe em 2017–2018 e fica de fora.
- Faltam ~1% das horas na maioria dos anos e 5% em 2020–2021. A rajada de vento falta em 66% de 2018 e 11% de 2021.
- A chuva anual fica entre 1.900 e 2.760 mm, coerente com o clima de Manaus (~2.300 mm).
- Uso: **conferir o ERA5 contra a medição real**, e usar a medição como variável onde ela existir.

### 12. Conferência cruzada: as grades erram muito a chuva forte de Manaus ⚠️
- **Fuso:** o INMET grava em **UTC**; o Open-Meteo foi pedido em hora de Manaus. Com o deslocamento de −4 h, a correlação da temperatura horária com o ERA5 sobe de 0,59 para **0,94**, o que confirma o ajuste. Na padronização, o INMET leva −4 h.
- **Chuva diária contra a estação A101** (fev/2024 → out/2026, os mesmos 1.002 dias para as três fontes; calculado em `analise/eda.py`, bloco `conferencia_grades`):

| Fonte | Correlação | Correlação de postos | Pega dia de chuva forte | Correlação da rajada |
|---|---|---|---|---|
| ERA5 | 0,43 | 0,65 | 41% | 0,23 |
| Previsão arquivada | 0,45 | 0,61 | 54% | 0,40 |
| Previsão da véspera | 0,40 | 0,57 | **38%** | 0,29 |

  "Pega dia de chuva forte" = dos 114 dias com mais de 20 mm na estação, em quantos a fonte também marcou mais de 20 mm (máximo dos 5 pontos).
- **Correção (2026-12-25):** a primeira versão desta tabela dizia 61%, 55% e 37%. Ela tinha sido feita à mão, com critérios misturados: para o ERA5, a conta contava acerto quando a grade passava de **10 mm**, não de 20 mm. Refeita no código com o mesmo critério para as três fontes, a leitura muda: **o próprio ERA5 já perde a maioria dos temporais** (41%), e a previsão da véspera perde só um pouco mais (38%). Agora a tabela é recalculada a cada rodada e testada.
- **Leitura:** tempestade amazônica é convectiva e local. Grade de 7–28 km suaviza o pico. A previsão da véspera perde quase 2 de cada 3 dias de chuva forte, mas a grade "observada" também perde mais da metade.
- **Consequências para o método:**
  1. Existe um **teto de previsibilidade** vindo do clima. O relatório vai dizer isso abertamente, em vez de esconder.
  2. Usar como variável o **máximo entre os 5 pontos**, e não só a média: a tempestade cai em algum lugar da cidade.
  3. O ERA5 superestima a chuva anual em ~15–35% em relação à estação. Ele serve para o **padrão** do dia (choveu muito ou pouco), não para milímetros absolutos.
  4. Testar o CAPE (energia para tempestade) como sinal complementar à chuva prevista.

### 13. A causa passou a ser registrada de outro jeito em 2021 ⚠️
- A parte "clima" do alvo sobe de 9,8% (2017–2020) para 21,4% (2021–2026), e "equipamento" cai de 67% para 40%. Nesse tempo choveu **menos**.
- Leitura: mudança de registro (taxonomia PRODIST), não do tempo. Antes de 2021, quedas de clima eram lançadas como equipamento.
- Consequência: o alvo **total** usa 2017–2026; qualquer alvo **por causa** começa em 2021. Detalhes em `analise/README.md`.

### 14. Rajada do ERA5 tem sinal contrário ⚠️
- A rajada diária do ERA5 tem correlação negativa com as quedas por clima (−0,11): ela é maior na estação seca e não capta a rajada do temporal local.
- Consequência: não entra crua no modelo; testar rajada prevista e CAPE no lugar.

### 15. Queimadas: só o satélite de referência ✅
- **Fonte:** Programa Queimadas do INPE. De 2017 a 2025, o arquivo anual `Brasil_sat_ref` (só o satélite de referência). Em 2026 ainda não há arquivo anual, então usamos o mensal com todos os satélites e filtramos o de referência.
- **Qual é o satélite de referência:** conferido em set/2025, os 28.214 focos do arquivo anual batem um a um com o `AQUA_M-T` do arquivo mensal. O satélite é o mesmo de ponta a ponta.
- **Por que não somar todos os satélites:** satélites novos (NOAA-20, NOAA-21, GOES-19) entraram no meio do período e multiplicam a contagem. A série total cresceria por causa do satélite, não do fogo.
- **Deriva da órbita ⚠️:** a passagem do Aqua foi ficando mais tarde: ~13,5 h em Manaus de 2017 a 2021, 14,2 h em 2024, 15,7 h em 2026. Mais tarde fica mais perto do pico diário do fogo, então a contagem tende a subir sem mais fogo. **Contagens de anos diferentes não usam a mesma régua.** Comparações dentro do mesmo mês continuam valendo, e o modelo usa a variável padronizada dentro de cada ano.
- **Limites:** o AQUA passa uma vez por dia, à tarde; dia nublado conta menos focos. Por isso a análise usa a soma dos 7 dias anteriores.
- **Fuso:** o horário vem em UTC; o dia é contado em hora de Manaus (−4 h).


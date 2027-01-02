# Comparador bairro × bairro — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Escolher dois bairros e ver, de um jeito fácil de entender só de olhar, qual tem mais chance de faltar luz, por quanto, e se essa diferença costuma se repetir no ano seguinte.

**Architecture:** O pipeline (`pipeline/exportar_bairros.py`) calcula uma tabela de confiança (com que frequência o bairro pior num ano continuou pior no seguinte, por tamanho da diferença) e grava em `bairros.js`. Um arquivo novo, `site/comparar.js`, guarda a lógica pura (frase, razão, link `#a/b`) e é testado no Node. O `site/index.html` ganha a aba "Comparar" e o botão no resultado, e monta a tela usando `Comparar.*`.

**Tech Stack:** Python 3.13 + DuckDB + pandas + pytest (pipeline); JS puro + GSAP 3.13 já carregado (site); Node 26 para testar o JS; Vercel estático.

**Spec:** `docs/superpowers/specs/2027-01-02-comparador-bairros-design.md`

## Global Constraints

- Visual "fácil de entender só de olhar": a frase-resposta vem primeiro; cor fixa por bairro — **A = azul #548CFF**, **B = preto #050505** — a mesma no título, na barra e na linha do gráfico.
- Na tela não aparece "Spearman", "IC", "p10" nem "p90". A incerteza aparece só como frase.
- Nada sai do navegador. O comparador usa apenas `window.BAIRROS` (e `Local`, já existente, para endereço/CEP/GPS).
- Paleta branco #FFFFFF / preto #050505 / azul #548CFF e as animações GSAP que já existem. Respeitar `prefers-reduced-motion` (variável `calmo` no index).
- Mudou algum `<script>` embutido do `site/index.html`? Rodar `python pipeline/seguranca_site.py`, que regenera o `site/vercel.json` (o teste de CSP pega se esquecer).
- O número grande de cada bairro é o mesmo da página do bairro: `E(b).chance` (estimativa "perfil"; na Zona rural, o oficial 2025).
- Textos em português do Brasil, simples, sem jargão.
- O `exportar_bairros.py` grava tanto `front/bairros.js` quanto `site/bairros.js`: rodar com `--sem-rede` para não baixar previsão nova.
- Commits com o e-mail noreply do GitHub que já está na config do repo, terminando em `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Os dois campos com o mesmo bairro** (`#taruma/taruma`) → mostra o bairro uma vez só e pede para escolher outro; nunca "1× mais".
2. **Link com bairro inexistente ou acento/maiúscula trocados** (`#Tarumã/xyz`) → abre só o bairro válido (ou nada) sem erro no console; o `#bairro` simples antigo continua funcionando.
3. **Bairro sem dados no ano escolhido no mês a mês** (ex.: só 2025) → aquela linha some com aviso curto, sem quebrar o gráfico.
4. **Celular 320 px** → os dois bairros ficam um embaixo do outro e a frase-resposta fica visível sem rolar depois de abrir a comparação.
5. **Navegador sem `navigator.share` nem `clipboard`** (http, iframe) → o botão mostra o link selecionável em vez de falhar calado.

---

### Task 1: Tabela de confiança no pipeline

**Files:**
- Modify: `pipeline/exportar_bairros.py`
- Test: `tests/test_comparador.py` (novo)

**Interfaces:**
- Produces: `confianca_por_razao(t: pd.DataFrame, pares: tuple[tuple[int, int], ...] = ((2023, 2024), (2024, 2025))) -> dict`, onde `t` tem as colunas `bairro_nome, ano, chance_dia`.
- Produces: a constante `FAIXAS_RAZAO = (1.0, 1.25, 1.5, 2.0, 3.0)`; a última faixa vai até o infinito.
- Produces: em `bairros.js`, a chave de topo `"confianca"` com o formato
  `{"anos": [[2023, 2024], [2024, 2025]], "faixas": [{"de": 1.0, "ate": 1.25, "pares": int, "mantem": float}, …, {"de": 3.0, "ate": null, …}]}`.
  `mantem` é a fração (4 casas) dos pares em que o bairro pior no 1º ano continuou pior no 2º.
  Para cada par de anos e cada par não ordenado de bairros com chance nos dois anos, `r = max/min` no 1º ano.
  Empate exato no 2º ano conta como "não manteve". Pares com chance 0 em algum dos anos ficam de fora.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_comparador.py`:

```python
def tabela(linhas):  # (bairro, ano, chance)
    return pd.DataFrame(linhas, columns=["bairro_nome", "ano", "chance_dia"])

def test_confianca_conta_pares_e_mantem():
    t = tabela([("A", 2023, .04), ("B", 2023, .01), ("C", 2023, .011),
                ("A", 2024, .05), ("B", 2024, .02), ("C", 2024, .019)])
    r = eb.confianca_por_razao(t, ((2023, 2024),))
    f = {x["de"]: x for x in r["faixas"]}
    # A×B r=4 mantém; A×C r≈3.64 mantém; B×C r=1.1 (C pior) não mantém (C ficou melhor)
    assert f[3.0]["pares"] == 2 and f[3.0]["mantem"] == 1.0
    assert f[1.0]["pares"] == 1 and f[1.0]["mantem"] == 0.0
    assert f[3.0]["ate"] is None and r["anos"] == [[2023, 2024]]

def test_confianca_ignora_zero_e_empate_nao_mantem():
    t = tabela([("A", 2023, .02), ("B", 2023, .01), ("Z", 2023, 0.0),
                ("A", 2024, .03), ("B", 2024, .03), ("Z", 2024, .01)])
    f = {x["de"]: x for x in eb.confianca_por_razao(t, ((2023, 2024),))["faixas"]}
    assert sum(x["pares"] for x in f.values()) == 1          # só A×B (Z tem zero)
    assert f[2.0]["mantem"] == 0.0                           # r=2 empatou no ano seguinte

@pytest.mark.dados
def test_confianca_real_no_bairros_js():
    c = carregar_js(RAIZ / "site/bairros.js")["confianca"]
    assert [x["de"] for x in c["faixas"]] == [1.0, 1.25, 1.5, 2.0, 3.0]
    assert sum(x["pares"] for x in c["faixas"]) == 2 * 64 * 63 // 2   # 64 bairros, 2 pares de anos
    assert c["faixas"][-1]["mantem"] >= c["faixas"][0]["mantem"]      # diferença grande se mantém mais
```

(`carregar_js` igual ao de `tests/test_pagina_bairro.py`, recebendo o caminho. Se algum bairro não tiver 2023, ajuste o total esperado para a contagem real e deixe o número fixo no teste, com um comentário.)

- [ ] **Step 2: Rodar e ver falhar** — `.venv/Scripts/python -m pytest tests/test_comparador.py -v` → FAIL (`confianca_por_razao` não existe).
- [ ] **Step 3: Implementar `confianca_por_razao`** em `pipeline/exportar_bairros.py`. Em `main()`, ler `bairro_ano.parquet` nos anos 2023–2025 e gravar `saida["confianca"]`. É produto cartesiano em pandas/itertools, sem rede.
- [ ] **Step 4: Regerar e rodar** — `.venv/Scripts/python pipeline/exportar_bairros.py --sem-rede` e depois `.venv/Scripts/python -m pytest tests/test_comparador.py tests/test_pagina_bairro.py -v` → PASS. Anotar no commit os valores de `mantem` de cada faixa.
- [ ] **Step 5: Commit** — `git add pipeline/exportar_bairros.py tests/test_comparador.py site/bairros.js front/bairros.js && git commit -m "Comparador: quanto uma diferença entre bairros se repete no ano seguinte"`

### Task 2: Lógica pura do comparador (`site/comparar.js`)

**Files:**
- Create: `site/comparar.js` (expõe `window.Comparar`; funciona no Node com `global.window = global`, como o `local.js`)
- Test: `tests/test_comparador.py` (mais testes, no mesmo padrão de `rodar_local` em `tests/test_mapa_local.py`)

**Interfaces:**
- Consumes: `window.BAIRROS.confianca` (Task 1).
- Produces:
  - `Comparar.razao(cA: number, cB: number) -> number` — `max/min`, nunca < 1.
  - `Comparar.vezes(r: number) -> string` — texto da diferença:
    `r < 1.1` → `"quase a mesma chance"`;
    `1.1 ≤ r < 1.9` → `"N% mais chance"`, com N = `round((r−1)*10)*10` (1,43 → "40% mais chance");
    `r ≥ 1.9` → `"cerca de K× mais chance"`, com K = `round(r*2)/2` escrito em pt-BR (2,26 → "cerca de 2,5× mais chance"; 2,0 → "cerca de 2× mais chance").
  - `Comparar.frase(a: {nome, chance}, b: {nome, chance}, confianca) -> {pior: "a"|"b"|null, titulo: string, confianca: string}`:
    - `titulo`: `"<pior> tem <vezes> de faltar luz que <melhor>"`; se `r < 1.1`: `"<A> e <B> têm quase a mesma chance de faltar luz"` com `pior: null`.
    - `confianca`: acha a faixa de `r`. Se `mantem ≥ 0.8`: `"Diferenças desse tamanho se repetiram no ano seguinte em N de cada 10 casos."` (N = `round(mantem*10)`). Senão: `"A diferença é pequena e pode ser acaso do ano."`. Se `r < 1.1`: string vazia.
    - Decisão do plano: a sobreposição de faixas não entra na regra, porque a faixa provável usa o mesmo multiplicador para todo bairro (×0,787–×1,726) e seria redundante com a razão.
  - `Comparar.lerHash(h: string, bairros: Array<{nome}>, slug: fn) -> {a: obj|null, b: obj|null}` — aceita `"taruma"`, `"taruma/compensa"` e partes inválidas (que viram `null`); é tolerante a maiúscula e acento via `slug`.
  - `Comparar.hashDe(a, b, slug) -> string` — `"taruma/compensa"` ou, sem `b`, `"taruma"`.
  - `Comparar.slug(s) -> string` — a mesma regra do `slug` do index (chave sem acento, minúscula, espaço → "-"). O index passa a usar `Comparar.slug` para não haver duas versões.

- [ ] **Step 1: Escrever os testes que falham** — uma função `rodar_comparar(expr_js)` chama `node -e` carregando `bairros.js` e `comparar.js` e imprime `JSON.stringify(eval(expr))`. Testes:

```python
def test_vezes():
    assert js("[1.05,1.43,1.9,2.26,3.1].map(Comparar.vezes)") == [
        "quase a mesma chance", "40% mais chance", "cerca de 2× mais chance",
        "cerca de 2,5× mais chance", "cerca de 3× mais chance"]

def test_frase_pior_e_confianca():
    conf = {"faixas": [{"de": 1.0, "ate": 1.25, "mantem": 0.55}, {"de": 1.25, "ate": 1.5, "mantem": 0.6},
                       {"de": 1.5, "ate": 2.0, "mantem": 0.7}, {"de": 2.0, "ate": 3.0, "mantem": 0.83},
                       {"de": 3.0, "ate": None, "mantem": 0.94}]}
    f = js(f"Comparar.frase({{nome:'Tarumã',chance:.065}},{{nome:'Compensa',chance:.021}},{json.dumps(conf)})")
    assert f["pior"] == "a" and f["titulo"] == "Tarumã tem cerca de 3× mais chance de faltar luz que Compensa"
    assert f["confianca"] == "Diferenças desse tamanho se repetiram no ano seguinte em 9 de cada 10 casos."
    g = js(f"Comparar.frase({{nome:'A',chance:.02}},{{nome:'B',chance:.03}},{json.dumps(conf)})")
    assert g["pior"] == "b" and g["confianca"] == "A diferença é pequena e pode ser acaso do ano."
    h = js(f"Comparar.frase({{nome:'A',chance:.02}},{{nome:'B',chance:.021}},{json.dumps(conf)})")
    assert h["pior"] is None and h["confianca"] == ""

def test_hash_ida_e_volta_e_invalidos():
    assert js("Comparar.hashDe({nome:'Tarumã'},{nome:'Compensa'},Comparar.slug)") == "taruma/compensa"
    r = js("(({a,b})=>[a&&a.nome,b&&b.nome])(Comparar.lerHash('TARUMÃ/xyz',BAIRROS.bairros,Comparar.slug))")
    assert r == ["Tarumã", None]
    assert js("Comparar.lerHash('',BAIRROS.bairros,Comparar.slug)") == {"a": None, "b": None}
    assert js("Comparar.lerHash('compensa',BAIRROS.bairros,Comparar.slug).a.nome") == "Compensa"

def test_slug_igual_ao_do_python_para_os_64():  # chave() do pipeline é a fonte da regra
    nomes = [b["nome"] for b in carregar_js(RAIZ / "site/bairros.js")["bairros"]]
    assert js("BAIRROS.bairros.map(b=>Comparar.slug(b.nome))") == [eb.chave(n).lower().replace(" ", "-") for n in nomes]
```

(Marcar com `@pytest.mark.skipif(not NODE, …)` como em `test_mapa_local.py`. `test_slug…` também leva `@pytest.mark.dados` se precisar de data/; `site/bairros.js` está no repo, então não precisa.)

- [ ] **Step 2: Rodar e ver falhar** — `.venv/Scripts/python -m pytest tests/test_comparador.py -v` → FAIL (não existe `comparar.js`).
- [ ] **Step 3: Implementar `site/comparar.js`** com as funções acima, no padrão IIFE do `local.js`.
- [ ] **Step 4: Rodar** — mesmo comando → PASS.
- [ ] **Step 5: Commit** — `git add site/comparar.js tests/test_comparador.py && git commit -m "Comparador: frase, diferença e link #a/b"`

### Task 3: Tela do comparador no site

**Files:**
- Modify: `site/index.html` (HTML da aba, CSS, script inline), `site/vercel.json` (regenerado)
- Test: `tests/test_comparador.py` (testes estáticos do HTML) + checagem visual

**Interfaces:**
- Consumes: `Comparar.*` (Task 2), `window.BAIRROS`, `E(b)`, `esc`, `pct`, `fmt`, `porNome`, `mostrar`, `painel`, `aba`, `ano`, `calmo`, `EASE`, `Local` (já existem no index).
- Produces:
  - A aba `<button role="tab" id="t-comparar">Comparar</button>` depois de "Como calculamos". O laço `["meses","ranking","metodo"]` em `painel()` e nos listeners vira `["meses","ranking","metodo","comparar"]`.
  - Um botão `<button type="button" id="comparar" class="btn o">Comparar com outro bairro</button>` no cartão do resultado (a posição fica com o construtor, perto de `#rtxt`). Ele faz `aba = "comparar"; painel();` e rola até `#abas`.
  - Uma variável de estado `outro` (o bairro B, ou `null`). A aba mostra um campo de busca para B com a mesma lista de sugestões (`filtrar`), e um botão "trocar" que inverte A e B.
  - Hash: `location.hash = "#" + Comparar.hashDe(atual, outro, Comparar.slug)` quando B é escolhido. `pelaHash`/`hashchange` usam `Comparar.lerHash`: com `b`, abre o bairro A, guarda `outro = b`, põe `aba = "comparar"` e mostra o painel.
  - `<script src="comparar.js"></script>` logo depois de `alerta.js` (é do mesmo domínio, não precisa de SRI).

O layout da aba "Comparar", de cima para baixo (o mesmo `#painel` das outras abas):

```
 [ Tarumã ▾ ]  ⇄  [ Compensa ▾ ]                 ← campos; A com borda azul, B com borda preta
 Tarumã tem cerca de 3× mais chance de faltar luz que Compensa      ← h2, nome do pior na cor dele
 Diferenças desse tamanho se repetiram no ano seguinte em 9 de cada 10 casos.   ← p
 Tarumã    ████████████████████  6,5% por dia · 1 dia a cada 15    ← barra azul, largura ∝ chance
 Compensa  ██████                2,3% por dia · 1 dia a cada 43    ← barra preta
 ┌ quedas no ano ┐ ┌ horas sem luz ┐ ┌ casas sem nenhuma queda ┐   ← 3 cartões, A em cima e B embaixo,
 │ 24  ·  8      │ │ 31 h · 9 h    │ │ 2%  ·  12%              │     o pior valor em negrito (ano escolhido)
 [2025|2024]   mês a mês: duas linhas (azul A, preta B) + rótulos Jan…Dez
 [ Compartilhar ]
```

- Regras da tela:
  - Sem B ainda: mostra só o campo B focado e o texto "Escolha outro bairro para comparar com <A>.".
  - B igual a A: o mesmo texto, com "Escolha um bairro diferente de <A>."
  - "quedas no ano", "horas" e "sem queda" vêm de `b.anos[ano]` (`quedas_ano`, `horas_ano`, `sem_queda`); se faltar o ano, o cartão mostra "sem dado em <ano>".
  - Mês a mês: SVG com duas `<polyline>` em 12 pontos (`b.anos[ano].meses`). Se faltar o ano de um bairro, a linha dele some e aparece "<B> sem dados em <ano>".
  - Compartilhar: `navigator.share({title, url})`; sem ela, `navigator.clipboard.writeText(url)` e o status "Link copiado"; sem nenhuma das duas, mostra o link num `<input readonly>` já selecionado.
  - Animação (só quando `!calmo`): as barras crescem de `scaleX: 0` (expo.out, 0,8 s, stagger 0,1) e as linhas desenham com `stroke-dashoffset`. Seguir o padrão de `painel()`.
  - Celular (≤ 520 px): os cartões ficam em coluna e os campos ocupam a largura toda; a frase-resposta sobe para logo abaixo dos campos.

- [ ] **Step 1: Escrever os testes estáticos que falham** em `tests/test_comparador.py`:

```python
HTML = (RAIZ / "site/index.html").read_text("utf-8")
def test_aba_e_botao_existem():
    assert 'id="t-comparar"' in HTML and 'id="comparar"' in HTML
    assert '<script src="comparar.js"></script>' in HTML
def test_sem_jargao_na_aba_comparar():
    bloco = HTML[HTML.index('aba === "comparar"'):][:6000]
    for palavra in ("Spearman", "IC ", "p10", "p90", "intervalo de confiança"):
        assert palavra not in bloco
def test_index_usa_um_slug_so():
    assert "const slug = s =>" not in HTML and "Comparar.slug" in HTML
```

- [ ] **Step 2: Rodar e ver falhar** — `.venv/Scripts/python -m pytest tests/test_comparador.py -v` → os 3 testes novos falham.
- [ ] **Step 3: Implementar a aba, o botão, o hash e o compartilhar** no `site/index.html`, conforme o layout e as regras acima.
- [ ] **Step 4: Regenerar a CSP e rodar a suíte inteira** — `.venv/Scripts/python pipeline/seguranca_site.py` e depois `.venv/Scripts/python -m pytest -q` → tudo passa (a suíte estava em 259, mais os novos).
- [ ] **Step 5: Checagem visual** — servir `site/` (`.venv/Scripts/python -m http.server 8765 -d site`) e capturar com o Edge sem janela (`msedge --headless=new --screenshot=… --window-size=…`) ou com `npx playwright`, gravando na pasta temporária do scratchpad:
  `#taruma/compensa` em 1440 e em 360 px, `#compensa/compensa`, `#taruma/xyz`, e o modo de movimento reduzido.
  Conferir: nada vaza; a frase-resposta fica visível sem rolar em 360 px; as cores de A e B batem entre título, barra e linha; o console não mostra erro.
- [ ] **Step 6: Crítico cego** — mandar a pasta de capturas para o agente `critico-cego-design` sem contar a intenção. Critério: ele sabe dizer qual bairro é pior e por quanto. Corrigir o que ele apontar de confuso e capturar de novo.
- [ ] **Step 7: Commit** — `git add site/index.html site/vercel.json tests/test_comparador.py && git commit -m "Site: aba e botão para comparar dois bairros"`

### Task 4: Publicar

**Files:** nenhum novo (só o deploy e a memória)

- [ ] **Step 1: Pedir o ok do usuário** para o deploy e o push, mostrando as capturas.
- [ ] **Step 2: Deploy** — `cd site && vercel deploy --prod --yes --scope team_nuZFRulnxEUcgB9XYBjWpXpk`. Depois abrir `https://luz-manaus.vercel.app/#taruma/compensa` e conferir os cabeçalhos CSP com `curl -sI`.
- [ ] **Step 3: Push** — `git push` e conferir que a CI ficou verde (`gh run list -L 1`).
- [ ] **Step 4: Registrar na memória do projeto** o que foi ao ar.

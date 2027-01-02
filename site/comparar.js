/* Comparador de dois bairros: só contas e textos, sem mexer na página (testado no Node).
   - razao(cA, cB): quantas vezes a chance maior é a menor (nunca menos que 1).
   - vezes(r): a diferença em palavras ("40% mais chance", "cerca de 3× mais chance").
   - frase(a, b, confianca): a resposta de cima e a frase de confiança, com a tabela de BAIRROS.confianca
     (em que fração dos pares de bairros o pior num ano continuou pior no ano seguinte).
   - lerHash / hashDe: o link "#taruma/compensa". */
(function (raiz) {
  const chave = s => String(s).normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toUpperCase().replace(/[^A-Z0-9]+/g, " ").trim();
  const slug = s => chave(s).toLowerCase().replace(/ /g, "-");
  const num = (x, d) => Number(x).toLocaleString("pt-BR", {maximumFractionDigits: d});

  const QUASE = 1.1, DOBRO_DE = 1.7, VEZES_DE = 1.9, CONFIA = 0.8, ACASO = 0.6;

  function razao(cA, cB) {
    const hi = Math.max(cA, cB), lo = Math.max(Math.min(cA, cB), 1e-9);
    return hi / lo;
  }

  function vezes(r) {
    if (r < QUASE) return "quase a mesma chance";
    if (r < DOBRO_DE) return `${Math.round((r - 1) * 10) * 10}% mais chance`;
    if (r < VEZES_DE) return "quase o dobro de chance";
    return `cerca de ${num(Math.round(r * 2) / 2, 1)}× mais chance`;
  }

  function faixa(r, confianca) {
    const fs = (confianca && confianca.faixas) || [];
    return fs.find(f => r >= f.de && (f.ate == null || r < f.ate)) || null;
  }

  function frase(a, b, confianca) {
    const r = razao(a.chance, b.chance);
    if (r < QUASE) return {pior: null, razao: r, firme: false, titulo: `${a.nome} e ${b.nome} têm quase a mesma chance de faltar luz`, confianca: ""};
    const pior = a.chance >= b.chance ? "a" : "b";
    const [p, m] = pior === "a" ? [a, b] : [b, a];
    const f = faixa(r, confianca);
    // a frase sempre diz o número do teste, arredondado para baixo (nunca parece mais firme do que é);
    // abaixo de 8 em 10 ela avisa, e perto de 5 em 10 diz que é quase cara ou coroa
    const n = f && f.mantem != null ? Math.floor(f.mantem * 10 + 1e-9) : null, firme = n != null && f.mantem >= CONFIA;
    const conf = n == null ? "" : firme
      ? `Diferenças desse tamanho se repetiram no ano seguinte em ${n} de cada 10 casos.`
      : f.mantem < ACASO
        ? `Diferença pequena: no ano seguinte, o pior continuou pior em só ${n} de cada 10 casos, quase como tirar cara ou coroa.`
        : `Nem sempre se repete: diferenças desse tamanho se mantiveram no ano seguinte em ${n} de cada 10 casos.`;
    return {pior, razao: r, firme, titulo: `${p.nome} tem ${vezes(r)} de faltar luz que ${m.nome}`, confianca: conf};
  }

  function lerHash(h, bairros, sl = slug) {
    const partes = String(h || "").replace(/^#/, "").split("/").map(x => { try { return decodeURIComponent(x); } catch (e) { return x; } });
    const achar = x => (x ? bairros.find(b => sl(b.nome) === sl(x)) || null : null);
    return {a: achar(partes[0]), b: achar(partes[1])};
  }

  function hashDe(a, b, sl = slug) {
    return b ? `${sl(a.nome)}/${sl(b.nome)}` : sl(a.nome);
  }

  raiz.Comparar = {razao, vezes, frase, lerHash, hashDe, slug, chave};
})(typeof window !== "undefined" ? window : globalThis);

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

  const QUASE = 1.1, VEZES_DE = 1.9, CONFIA = 0.8;

  function razao(cA, cB) {
    const hi = Math.max(cA, cB), lo = Math.max(Math.min(cA, cB), 1e-9);
    return hi / lo;
  }

  function vezes(r) {
    if (r < QUASE) return "quase a mesma chance";
    if (r < VEZES_DE) return `${Math.round((r - 1) * 10) * 10}% mais chance`;
    return `cerca de ${num(Math.round(r * 2) / 2, 1)}× mais chance`;
  }

  function faixa(r, confianca) {
    const fs = (confianca && confianca.faixas) || [];
    return fs.find(f => r >= f.de && (f.ate == null || r < f.ate)) || null;
  }

  function frase(a, b, confianca) {
    const r = razao(a.chance, b.chance);
    if (r < QUASE) return {pior: null, razao: r, titulo: `${a.nome} e ${b.nome} têm quase a mesma chance de faltar luz`, confianca: ""};
    const pior = a.chance >= b.chance ? "a" : "b";
    const [p, m] = pior === "a" ? [a, b] : [b, a];
    const f = faixa(r, confianca);
    const conf = f && f.mantem != null && f.mantem >= CONFIA
      ? `Diferenças desse tamanho se repetiram no ano seguinte em ${Math.round(f.mantem * 10)} de cada 10 casos.`
      : "A diferença é pequena e pode ser acaso do ano.";
    return {pior, razao: r, titulo: `${p.nome} tem ${vezes(r)} de faltar luz que ${m.nome}`, confianca: conf};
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

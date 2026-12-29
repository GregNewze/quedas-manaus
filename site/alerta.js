// Alerta de agora: chuva das últimas 3 h nos pluviômetros do CEMADEN perto de você.
// Privacidade: o pedido vai só para /api/chuva (este mesmo site), sem nenhum parâmetro. A lista de
// estações é a mesma para todo mundo; a conta de "perto de você" é feita aqui, no seu aparelho.
(function () {
  const km = (la1, lo1, la2, lo2) => {
    const r = Math.PI / 180, a = Math.sin((la2 - la1) * r / 2) ** 2 + Math.cos(la1 * r) * Math.cos(la2 * r) * Math.sin((lo2 - lo1) * r / 2) ** 2;
    return 6371 * 2 * Math.asin(Math.sqrt(a));
  };
  let pedido = null;
  function buscar() {
    if (!pedido) pedido = fetch("/api/chuva", {credentials: "omit", cache: "default"})
      .then(r => r.ok ? r.json() : null).catch(() => null);
    return pedido;
  }
  // mesma conta do teste (analise/teste_alerta_agora.py): média das estações com peso 1/(d+1)²
  function paraPonto(lon, lat, dados, faixas) {
    const est = (dados && dados.estacoes) || [];
    if (est.length < 3 || !Number.isFinite(lon) || !Number.isFinite(lat)) return null;
    let s = 0, w = 0, perto = Infinity;
    for (const e of est) {
      const d = km(lat, lon, e.lat, e.lon), p = 1 / (d + 1) ** 2;
      s += p * e.mm3h; w += p; perto = Math.min(perto, d);
    }
    const mm = s / w;
    const faixa = faixas.find(f => mm >= f.de_mm && (f.ate_mm == null || mm < f.ate_mm)) || faixas[0];
    return {mm, faixa, estacoes: est.length, perto_km: perto};
  }
  window.Alerta = {buscar, paraPonto};
})();

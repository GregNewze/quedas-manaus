/* Acha o bairro de um lugar. Nada daqui é guardado nem enviado para este site.
   - acharBairro(lon, lat): compara o ponto com o mapa do IBGE (window.MAPA) aqui no navegador.
   - minhaPosicao(): pede a localização ao aparelho; o ponto não sai do navegador.
   - porCep(cep): pergunta ao ViaCEP o endereço do CEP e depois procura o ponto no OpenStreetMap.
   - porEndereco(txt): procura o ponto do endereço no OpenStreetMap (Nominatim), só dentro de Manaus. */
(function (raiz) {
  const M = raiz.MAPA;
  const caixas = M.bairros.map(b => {
    let x0 = 180, y0 = 90, x1 = -180, y1 = -90;
    for (const a of b.aneis) for (const [x, y] of a) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    return [x0, y0, x1, y1];
  });

  function dentro(lon, lat, aneis) {        // regra par-ímpar: buracos ficam de fora
    let d = false;
    for (const a of aneis) for (let i = 0, j = a.length - 1; i < a.length; j = i++) {
      const [xi, yi] = a[i], [xj, yj] = a[j];
      if ((yi > lat) !== (yj > lat) && lon < (xj - xi) * (lat - yi) / (yj - yi) + xi) d = !d;
    }
    return d;
  }
  function metros(lon1, lat1, lon2, lat2) {
    const k = 111320, dx = (lon2 - lon1) * k * Math.cos(lat1 * Math.PI / 180), dy = (lat2 - lat1) * k;
    return Math.hypot(dx, dy);
  }
  function distBorda(lon, lat, aneis) {
    let m = Infinity;
    for (const a of aneis) for (let i = 1; i < a.length; i++) {
      const [x1, y1] = a[i - 1], [x2, y2] = a[i], vx = x2 - x1, vy = y2 - y1;
      const t = Math.max(0, Math.min(1, ((lon - x1) * vx + (lat - y1) * vy) / (vx * vx + vy * vy || 1)));
      m = Math.min(m, metros(lon, lat, x1 + t * vx, y1 + t * vy));
    }
    return m;
  }
  /* {nome, exato} — exato=false quando o ponto cai até 150 m fora de um bairro (rua na divisa, rio) */
  function acharBairro(lon, lat) {
    for (let i = 0; i < M.bairros.length; i++) {
      const [x0, y0, x1, y1] = caixas[i];
      if (lon >= x0 && lon <= x1 && lat >= y0 && lat <= y1 && dentro(lon, lat, M.bairros[i].aneis))
        return {nome: M.bairros[i].nome, exato: true};
    }
    let melhor = null, dm = 150;
    M.bairros.forEach(b => { const d = distBorda(lon, lat, b.aneis); if (d < dm) { dm = d; melhor = b.nome; } });
    return melhor ? {nome: melhor, exato: false} : null;
  }

  const comPrazo = (url, ms = 9000) => {
    const c = new AbortController(), t = setTimeout(() => c.abort(), ms);
    return fetch(url, {signal: c.signal, headers: {"Accept": "application/json"}, referrerPolicy: "strict-origin-when-cross-origin"})
      .then(r => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .finally(() => clearTimeout(t));
  };

  function minhaPosicao() {
    return new Promise((ok, falha) => {
      if (!navigator.geolocation) return falha(new Error("sem-gps"));
      navigator.geolocation.getCurrentPosition(
        p => ok({lon: p.coords.longitude, lat: p.coords.latitude, precisao: p.coords.accuracy}),
        e => falha(new Error(e.code === 1 ? "negado" : "sem-sinal")),
        {enableHighAccuracy: false, timeout: 12000, maximumAge: 300000});
    });
  }

  async function porEndereco(txt) {
    const [x0, y0, x1, y1] = M.caixa;
    const u = "https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&countrycodes=br&bounded=1"
      + `&accept-language=pt-BR&viewbox=${x0},${y1},${x1},${y0}&q=` + encodeURIComponent(`${txt}, Manaus, Amazonas`);
    const r = await comPrazo(u);
    if (!r.length) return null;
    return {lon: +r[0].lon, lat: +r[0].lat, rotulo: r[0].display_name.split(",").slice(0, 3).join(",").trim()};
  }

  async function porCep(cep) {
    const c = String(cep).replace(/\D/g, "");
    const v = await comPrazo(`https://viacep.com.br/ws/${c}/json/`);
    if (v.erro) return {erro: "cep"};
    if (v.localidade !== "Manaus") return {erro: "cidade", cidade: v.localidade};
    let ponto = null;
    if (v.logradouro) try { ponto = await porEndereco(`${v.logradouro}${v.bairro ? ", " + v.bairro : ""}`); } catch (e) {}
    return {bairroCep: v.bairro || null, rua: v.logradouro || "", ponto};
  }

  raiz.Local = {acharBairro, minhaPosicao, porEndereco, porCep, ehCep: s => /^\s*\d{5}-?\d{3}\s*$/.test(s)};
})(typeof window !== "undefined" ? window : globalThis);

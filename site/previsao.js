// Previsão do tempo ao vivo (Open-Meteo, sem chave, CC BY 4.0), média dos 5 pontos da cidade usados no estudo.
// Se a chamada falhar, a página usa a previsão que veio junto em bairros.js (window.BAIRROS.previsao).
window.buscarPrevisao = async function () {
  const P = [[-3.13, -60.02], [-2.99, -60.00], [-3.06, -59.92], [-3.07, -60.09], [-3.11, -59.96]];
  const V = ["precipitation_sum", "precipitation_probability_max", "wind_gusts_10m_max", "temperature_2m_max"];
  const url = "https://api.open-meteo.com/v1/forecast?" + new URLSearchParams({
    latitude: P.map(p => p[0]).join(","), longitude: P.map(p => p[1]).join(","),
    daily: V.join(","), timezone: "America/Manaus", forecast_days: "16",
  });
  try {
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 8000);
    const r = await fetch(url, {signal: ctl.signal});
    clearTimeout(t);
    if (!r.ok) throw new Error("HTTP " + r.status);
    const j = await r.json(), pts = Array.isArray(j) ? j : [j];
    const dias = pts[0].daily.time.map((dia, i) => {
      const o = {dia};
      for (const v of V) {
        const xs = pts.map(p => p.daily[v][i]).filter(x => x != null);
        o[v] = xs.length ? Math.round(10 * xs.reduce((a, b) => a + b, 0) / xs.length) / 10 : null;
      }
      return o;
    });
    return {dias, aoVivo: true, quando: new Date()};
  } catch (e) {
    const D = window.BAIRROS;
    return {dias: D.previsao, aoVivo: false, quando: new Date(D.previsao_baixada_em), erro: String(e)};
  }
};

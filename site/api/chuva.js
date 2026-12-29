// /api/chuva — chuva das últimas 3 h nos pluviômetros do CEMADEN em Manaus, para o "alerta de agora".
//
// Segurança e privacidade:
//  - o login do CEMADEN fica SÓ aqui, em variáveis de ambiente sensíveis do Vercel (CEMADEN_EMAIL,
//    CEMADEN_SENHA); nunca vai para o navegador nem para o código público;
//  - a função não recebe nada do visitante (nem localização, nem parâmetro): devolve a mesma lista de
//    estações para todo mundo, e o navegador escolhe as próximas de você no seu aparelho;
//  - não grava log de quem pediu; erros respondem só "indisponível", sem detalhe interno;
//  - cache de 10 min na CDN E na memória da função: mesmo que alguém fure o cache da CDN (ex.: ?x=123),
//    o CEMADEN recebe no máximo 1 pedido a cada 10 min por instância (o limite deles é 12 por minuto);
//    pedidos simultâneos viram uma chamada só; pedido com "?" é recusado sem chamar o CEMADEN;
//  - se o login for recusado, espera 15 min antes de tentar de novo (não travar a conta por excesso).
// Fonte obrigatória: "Dados da Rede Observacional do Cemaden/MCTIC".

const TOKEN_URL = "https://sgaa.cemaden.gov.br/SGAA/rest/controle-token/tokens";
const RECENTES = "https://sws.cemaden.gov.br/PED/rest/pcds/pcds-dados-recentes?rede=11&uf=AM&codibge=1302603&formato=JSON";
const SENSOR_CHUVA = 10;          // mm no intervalo (o 240 é intensidade)
const JANELA_MIN = 180;           // últimas 3 h
const VIVA_MIN = 90;              // estação calada há mais que isso fica de fora (não vira "0 mm")
const MAX_10MIN = 50;             // leitura acima disso em 10 min é defeito do sensor: estação fica de fora
const FONTE = "Dados da Rede Observacional do Cemaden/MCTIC";
const GUARDA_MS = 10 * 60e3;      // resposta boa fica 10 min na memória da instância
const ESPERA_FALHA_MS = 2 * 60e3; // falha qualquer: 2 min sem chamar de novo
const ESPERA_LOGIN_MS = 15 * 60e3;// login recusado: 15 min

let guardado = null;              // {em, corpo}
let emCurso = null;               // promessa da chamada em andamento (junta pedidos simultâneos)
let bloqueadoAte = 0;

async function comPrazo(url, opcoes = {}, ms = 8000) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), ms);
  try { return await fetch(url, {...opcoes, signal: ctl.signal}); } finally { clearTimeout(t); }
}

// "2026-12-29 06:20:00" em UTC
const utc = s => Date.parse(String(s).replace(" ", "T") + "Z");

function resumir(leituras, agora) {
  const porEstacao = new Map();
  for (const l of leituras) {
    if (l.id_sensor !== SENSOR_CHUVA || typeof l.valor !== "number") continue;
    if (!/A$/.test(String(l.codestacao))) continue;   // só pluviômetros (…A); …H é estação hidrológica, fora do teste
    const t = utc(l.datahora);
    if (!Number.isFinite(t) || t > agora + 5 * 60e3) continue;
    const e = porEstacao.get(l.codestacao) || {lat: l.latitude, lon: l.longitude, mm3h: 0, leituras: 0, ultima: 0, defeito: false};
    if (agora - t <= JANELA_MIN * 60e3) {
      if (l.valor < 0 || l.valor > MAX_10MIN) e.defeito = true;
      else { e.mm3h += l.valor; e.leituras += 1; }
    }
    e.ultima = Math.max(e.ultima, t);
    porEstacao.set(l.codestacao, e);
  }
  return [...porEstacao.values()]
    .filter(e => !e.defeito && e.leituras >= 2 && agora - e.ultima <= VIVA_MIN * 60e3
      && Number.isFinite(e.lat) && Number.isFinite(e.lon))
    .map(e => ({lat: +e.lat.toFixed(4), lon: +e.lon.toFixed(4), mm3h: +e.mm3h.toFixed(1)}));
}

// busca no CEMADEN; devolve o corpo JSON ou null. Nunca devolve token, e-mail nem mensagem de erro deles.
async function buscarCemaden() {
  const email = process.env.CEMADEN_EMAIL, senha = process.env.CEMADEN_SENHA;
  if (!email || !senha) return null;
  try {
    const login = await comPrazo(TOKEN_URL, {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({email, password: senha})});
    if (!login.ok) { bloqueadoAte = Date.now() + ESPERA_LOGIN_MS; return null; }
    const {token} = await login.json();
    if (typeof token !== "string" || !token) { bloqueadoAte = Date.now() + ESPERA_FALHA_MS; return null; }
    const r = await comPrazo(RECENTES, {headers: {token}});
    if (!r.ok) { bloqueadoAte = Date.now() + ESPERA_FALHA_MS; return null; }
    const dados = await r.json();
    if (!Array.isArray(dados)) { bloqueadoAte = Date.now() + ESPERA_FALHA_MS; return null; }
    const agora = Date.now();
    return JSON.stringify({atualizado: new Date(agora).toISOString(), janela_h: 3, estacoes: resumir(dados, agora), fonte: FONTE});
  } catch (e) {
    bloqueadoAte = Date.now() + ESPERA_FALHA_MS;
    return null;
  }
}

async function obter() {
  const agora = Date.now();
  if (guardado && agora - guardado.em < GUARDA_MS) return guardado.corpo;
  if (agora < bloqueadoAte) return guardado ? guardado.corpo : null;      // em espera: serve o último, se houver
  if (!emCurso) emCurso = buscarCemaden().then(corpo => {
    if (corpo) guardado = {em: Date.now(), corpo};
    return corpo || (guardado ? guardado.corpo : null);
  }).finally(() => { emCurso = null; });
  return emCurso;
}

async function handler(req, res) {
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  if (req.method !== "GET") { res.statusCode = 405; return res.end(); }
  // a página chama só "/api/chuva", sem parâmetro; qualquer "?..." é tentativa de furar o cache
  if (String(req.url || "").includes("?")) {
    res.statusCode = 400;
    res.setHeader("Cache-Control", "public, s-maxage=86400");
    return res.end(JSON.stringify({erro: "sem parâmetros"}));
  }
  const corpo = await obter();
  if (!corpo) {
    res.statusCode = 503;
    res.setHeader("Cache-Control", "public, s-maxage=120");
    return res.end(JSON.stringify({erro: "indisponível", fonte: FONTE}));
  }
  res.statusCode = 200;
  res.setHeader("Cache-Control", "public, s-maxage=600, stale-while-revalidate=300");
  res.end(corpo);
}

module.exports = handler;
module.exports.resumir = resumir;

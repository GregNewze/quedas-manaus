"""Alerta de agora no site: função /api/chuva (Vercel) + site/alerta.js. Foco em segurança e privacidade."""
import json
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SITE = RAIZ / "site"
API = SITE / "api" / "chuva.js"


def node(js: str) -> str:
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=RAIZ)
    assert r.returncode == 0, r.stderr
    return r.stdout


def segredos() -> list[str]:
    env = {}
    for l in (RAIZ / ".env").read_text("utf-8").splitlines():
        m = re.match(r"^([A-Z_]+)=(.*)$", l.strip())
        if m:
            env[m[1]] = m[2].strip().strip("'\"")
    return [v for k, v in env.items() if ("SENHA" in k or "EMAIL" in k or "USUARIO" in k) and len(v) >= 6]


FORA = {".venv", "data", ".git", ".vercel", "mlruns", ".impeccable", "__pycache__", ".pytest_cache"}


def publicados():
    """Tudo o que sobe para o GitHub ou para o ar: o projeto inteiro menos o que o .gitignore deixa de fora."""
    for p in RAIZ.rglob("*"):
        if p.is_file() and not FORA.intersection(p.relative_to(RAIZ).parts) and not p.name.startswith(".env") \
                and p.suffix not in {".log", ".db"}:
            yield p


@pytest.mark.skipif(not (RAIZ / ".env").exists(), reason="sem .env (CI): o teste de padrões abaixo cobre")
def test_nenhuma_credencial_em_arquivo_publicado():
    """Nada do .env pode aparecer em arquivo que sobe para o GitHub ou para o ar."""
    seg = segredos()
    assert seg, "o .env deveria ter as credenciais para o teste fazer sentido"
    for p in publicados():
        b = p.read_bytes()
        for s in seg:
            assert s.encode() not in b, f"credencial dentro de {p.relative_to(RAIZ)}"


SEGREDO = re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY"
                     rb"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}|[\w.+-]+@(gmail|hotmail|outlook|yahoo)\.[\w.]+", re.I)


def test_nenhum_token_chave_ou_email_pessoal_no_repositorio():
    """Roda também no CI: nenhum token, chave privada, JWT ou e-mail pessoal nos arquivos publicados."""
    achados = [str(p.relative_to(RAIZ)) for p in publicados() if SEGREDO.search(p.read_bytes())]
    assert not achados, achados


def test_env_nao_vai_para_o_deploy():
    ign = (SITE / ".vercelignore").read_text("utf-8").split()
    assert ".env*" in ign
    assert not list(SITE.rglob(".env*"))


def test_funcao_so_le_as_credenciais_do_ambiente_e_nao_le_o_visitante():
    js = API.read_text("utf-8")
    assert "process.env.CEMADEN_EMAIL" in js and "process.env.CEMADEN_SENHA" in js
    assert "console." not in js                                  # não registra nada
    for proibido in ("req.query", "req.body", "req.headers", "x-forwarded-for", "cookie", "remoteaddress"):
        assert proibido not in js.lower(), proibido               # não usa nada de quem pede
    assert js.count("req.url") == 1 and 'String(req.url || "").includes("?")' in js   # só para recusar "?"
    hosts = set(re.findall(r"https://([a-z0-9.\-]+)", js))
    assert hosts == {"sgaa.cemaden.gov.br", "sws.cemaden.gov.br"}


def test_sem_credencial_responde_indisponivel_sem_detalhe():
    out = node(f"""
      const h = require({json.dumps(str(API))});
      delete process.env.CEMADEN_EMAIL; delete process.env.CEMADEN_SENHA;
      const res = {{h: {{}}, setHeader(k, v) {{ this.h[k] = v; }}, end(b) {{ console.log(JSON.stringify({{s: this.statusCode, h: this.h, b}})); }}}};
      h({{method: "GET"}}, res);""")
    r = json.loads(out)
    assert r["s"] == 503 and json.loads(r["b"]) == {"erro": "indisponível", "fonte": "Dados da Rede Observacional do Cemaden/MCTIC"}


def test_resposta_tem_so_chuva_e_posicao_das_estacoes():
    """Login e dados simulados: a resposta não pode levar token, e-mail, nome nem código de estação."""
    out = node(f"""
      process.env.CEMADEN_EMAIL = "teste@exemplo.org"; process.env.CEMADEN_SENHA = "senha-teste";
      const agora = Date.now(), iso = m => new Date(agora - m * 60e3).toISOString().slice(0, 19).replace("T", " ");
      const L = (c, m, v, s = 10) => ({{codestacao: c + "1A", nome: "Bairro X", datahora: iso(m), id_sensor: s, latitude: -3.05, longitude: -60.0, valor: v}});
      const dados = [L("A", 170, 1.0), L("A", 100, 2.5), L("A", 20, 3.0), L("A", 20, 99, 240),   // viva: 6,5 mm
                     L("B", 175, 0), L("B", 160, 0),                                               // calada há > 90 min
                     L("C", 60, 0), L("C", 10, 70),                                                // defeito (> 50 mm)
                     L("D", 400, 5), L("D", 30, 0), L("D", 5, 0),                                   // leitura velha não conta
                     {{codestacao: "130260302H", datahora: iso(10), id_sensor: 10, latitude: -3.09, longitude: -60.0, valor: 4}},
                     {{codestacao: "130260302H", datahora: iso(70), id_sensor: 10, latitude: -3.09, longitude: -60.0, valor: 4}}];  // hidrológica: fora
      global.fetch = async (url, o) => url.includes("tokens")
        ? {{ok: true, json: async () => ({{token: "TOKEN-SECRETO"}})}}
        : {{ok: o.headers.token === "TOKEN-SECRETO", json: async () => dados}};
      const h = require({json.dumps(str(API))});
      const res = {{h: {{}}, setHeader(k, v) {{ this.h[k] = v; }}, end(b) {{ console.log(JSON.stringify({{s: this.statusCode, h: this.h, b}})); }}}};
      h({{method: "GET"}}, res);""")
    r = json.loads(out)
    corpo = r["b"]
    assert r["s"] == 200 and "s-maxage=600" in r["h"]["Cache-Control"]
    for vazado in ("TOKEN-SECRETO", "teste@exemplo.org", "senha-teste", "Bairro X", "codestacao"):
        assert vazado not in corpo
    d = json.loads(corpo)
    assert sorted(e["mm3h"] for e in d["estacoes"]) == [0.0, 6.5]
    assert set(d["estacoes"][0]) == {"lat", "lon", "mm3h"}


def test_so_aceita_get():
    out = node(f"""const h = require({json.dumps(str(API))});
      const res = {{setHeader() {{}}, end() {{ console.log(this.statusCode); }}}}; h({{method: "POST"}}, res);""")
    assert out.strip() == "405"


def test_alerta_js_so_chama_o_proprio_site_sem_parametro():
    js = (SITE / "alerta.js").read_text("utf-8")
    assert re.findall(r"fetch\(([^,)]+)", js) == ['"/api/chuva"']
    assert "credentials: \"omit\"" in js
    assert "localStorage" not in js and "cookie" not in js.lower()


def test_conta_perto_de_voce_igual_a_do_teste():
    out = node(f"""
      global.window = {{}}; require({json.dumps(str(SITE / "alerta.js"))});
      const f = [{{de_mm: 0, ate_mm: 0.2}}, {{de_mm: 0.2, ate_mm: 5}}, {{de_mm: 5, ate_mm: 20}}, {{de_mm: 20, ate_mm: null}}];
      const est = [{{lat: -3.0, lon: -60.0, mm3h: 30}}, {{lat: -3.1, lon: -60.0, mm3h: 0}}, {{lat: -3.2, lon: -60.0, mm3h: 0}}];
      const a = window.Alerta.paraPonto(-60.0, -3.0, {{estacoes: est}}, f);
      const b = window.Alerta.paraPonto(-60.0, -3.0, {{estacoes: est.slice(0, 2)}}, f);
      console.log(JSON.stringify([a.mm, f.indexOf(a.faixa), b]));""")
    mm, faixa, poucas = json.loads(out)
    w = [1, 1 / (11.12 + 1) ** 2, 1 / (22.24 + 1) ** 2]
    assert mm == pytest.approx(30 * w[0] / sum(w), rel=0.01) and faixa == 3
    assert poucas is None                                  # com menos de 3 estações vivas, não mostra nada


def test_faixas_da_pagina_vem_do_teste():
    t = (SITE / "bairros.js").read_text("utf-8")
    d = json.loads(t[len("window.BAIRROS = "):].rstrip().rstrip(";"))
    r = json.loads((RAIZ / "analise/resultados_alerta_agora.json").read_text("utf-8"))["chance_por_chuva_cemaden_3h"]
    base = r["sem chuva"]["chance_queda_3h"]
    assert [f["razao"] for f in d["alerta"]["faixas"]] == [round(v["chance_queda_3h"] / base, 2) for v in r.values()]


SIMULA = """
  process.env.CEMADEN_EMAIL = "teste@exemplo.org"; process.env.CEMADEN_SENHA = "senha-teste";
  const chamadas = {login: 0, dados: 0}; let loginOk = LOGIN_OK;
  const iso = m => new Date(Date.now() - m * 60e3).toISOString().slice(0, 19).replace("T", " ");
  const dados = [1, 2, 3].map(i => ({codestacao: "13026033" + i + "A", datahora: iso(10), id_sensor: 10, latitude: -3, longitude: -60, valor: 1}))
    .concat([1, 2, 3].map(i => ({codestacao: "13026033" + i + "A", datahora: iso(70), id_sensor: 10, latitude: -3, longitude: -60, valor: 1})));
  global.fetch = async (url) => {
    await new Promise(r => setTimeout(r, 20));
    if (url.includes("tokens")) { chamadas.login++; return {ok: loginOk, json: async () => ({token: "T"})}; }
    chamadas.dados++; return {ok: true, json: async () => dados};
  };
  const h = require(API);
  const pedir = (url = "/api/chuva", method = "GET") => new Promise(r => {
    const res = {h: {}, setHeader(k, v) { this.h[k] = v; }, end(b) { r({s: this.statusCode, b}); }};
    h({method, url}, res);
  });
"""


def simular(corpo: str, login_ok: bool = True) -> dict:
    js = "const API = " + json.dumps(str(API)) + ";\n" + SIMULA.replace("LOGIN_OK", "true" if login_ok else "false") \
        + "(async () => {" + corpo + "})();"
    return json.loads(node(js))


def test_furar_o_cache_com_parametro_nao_chega_no_cemaden():
    r = simular("""const a = await pedir("/api/chuva?x=1"), b = await pedir("/api/chuva?nocache=" + Math.random());
      console.log(JSON.stringify({a: a.s, b: b.s, ...chamadas}));""")
    assert r == {"a": 400, "b": 400, "login": 0, "dados": 0}


def test_muitos_pedidos_viram_uma_chamada_so():
    """100 pedidos ao mesmo tempo + 100 depois: o CEMADEN recebe 1 login e 1 consulta (memória de 10 min)."""
    r = simular("""const v = await Promise.all(Array.from({length: 100}, () => pedir()));
      const w = await Promise.all(Array.from({length: 100}, () => pedir()));
      console.log(JSON.stringify({ok: v.concat(w).every(x => x.s === 200), ...chamadas}));""")
    assert r == {"ok": True, "login": 1, "dados": 1}


def test_login_recusado_espera_antes_de_tentar_de_novo():
    """Senha errada/conta bloqueada: não insiste (evita travar a conta por excesso de tentativas)."""
    r = simular("""const a = await pedir(); for (let i = 0; i < 50; i++) await pedir();
      console.log(JSON.stringify({s: a.s, b: a.b, ...chamadas}));""", login_ok=False)
    assert r["s"] == 503 and r["login"] == 1 and r["dados"] == 0
    assert "teste@exemplo.org" not in r["b"] and "senha" not in r["b"]


def test_scripts_de_fora_tem_selo_de_integridade():
    html = (SITE / "index.html").read_text("utf-8")
    externos = re.findall(r'<script[^>]+src="https://[^"]+"[^>]*>', html)
    assert len(externos) == 3
    for tag in externos:
        assert re.search(r'integrity="sha512-[A-Za-z0-9+/=]{88}"', tag) and 'crossorigin="anonymous"' in tag, tag


def test_csp_atualizada_e_restrita():
    sys_path = str(RAIZ / "pipeline")
    import sys
    sys.path.insert(0, sys_path)
    import seguranca_site as sg
    html = (SITE / "index.html").read_text("utf-8")
    cfg = json.loads((SITE / "vercel.json").read_text("utf-8"))
    assert cfg == sg.config(html), "rode: python pipeline/seguranca_site.py"
    cab = {h["key"]: h["value"] for h in cfg["headers"][0]["headers"]}
    p = dict(x.strip().split(" ", 1) for x in cab["Content-Security-Policy"].split(";") if " " in x.strip())
    assert "'unsafe-inline'" not in p["script-src"] and "'unsafe-eval'" not in p["script-src"]
    assert p["default-src"] == "'none'" and p["frame-ancestors"] == "'none'" and p["object-src"] == "'none'"
    # para onde a página pode mandar dados = exatamente os serviços que o código usa
    js = "".join((SITE / f).read_text("utf-8") for f in ("local.js", "previsao.js", "alerta.js"))
    usados = {"https://" + h for h in re.findall(r"fetch\(\s*[`\"']https://([a-z0-9.\-]+)", js)}
    usados |= {"https://" + h for h in re.findall(r"https://([a-z0-9.\-]+)/[^\s\"'`]*\?", js)}
    assert set(p["connect-src"].split()) - {"'self'"} >= usados - {"https://open-meteo.com"}
    assert set(p["connect-src"].split()) == {"'self'", "https://api.open-meteo.com", "https://nominatim.openstreetmap.org", "https://viacep.com.br"}
    assert cab["X-Frame-Options"] == "DENY" and "geolocation=(self)" in cab["Permissions-Policy"]


def test_icone_e_manifesto():
    from PIL import Image
    html = (SITE / "index.html").read_text("utf-8")
    for tag in ('<link rel="icon" href="/icone.svg"', '<link rel="apple-touch-icon" href="/apple-touch-icon.png">',
                '<link rel="manifest" href="/manifest.webmanifest">'):
        assert tag in html
    m = json.loads((SITE / "manifest.webmanifest").read_text("utf-8"))
    for ic in m["icons"]:
        f = SITE / ic["src"].lstrip("/")
        assert f.exists(), f
        if ic["type"] == "image/png":
            assert Image.open(f).size == tuple(int(x) for x in ic["sizes"].split("x"))
    assert Image.open(SITE / "apple-touch-icon.png").size == (180, 180)
    assert "<script" not in (SITE / "icone.svg").read_text("utf-8")      # SVG servido sem código


def test_alvos_de_toque_no_celular():
    html = (SITE / "index.html").read_text("utf-8")
    assert "@media(max-width:700px),(pointer:coarse)" in html and "min-height:40px" in html
    assert '<span class="sm">Localização</span>' in html                  # "Minha localização" cortava em 320–375 px

"""Gera o ícone do Luz Manaus (3 versões) em SVG, no estilo das referências: squircle, degradê, raio
de vidro com sombra longa na diagonal."""
import math
from pathlib import Path

S = 1024
AQUI = Path(__file__).parent

def squircle(n=5.0, r=S / 2 - 8, c=S / 2, pts=240):
    p = []
    for i in range(pts):
        t = 2 * math.pi * i / pts
        ct, st = math.cos(t), math.sin(t)
        x = c + r * math.copysign(abs(ct) ** (2 / n), ct)
        y = c + r * math.copysign(abs(st) ** (2 / n), st)
        p.append(f"{x:.1f},{y:.1f}")
    return "M" + " L".join(p) + " Z"

# raio: gordo, inclinado, com cantos arredondados pelo traço
_R = [(598, 150), (282, 586), (488, 586), (418, 874), (742, 430), (540, 430)]
_cx = (min(x for x, _ in _R) + max(x for x, _ in _R)) / 2; _cy = (min(y for _, y in _R) + max(y for _, y in _R)) / 2
RAIO = [(round(S / 2 + (x - _cx) * .86), round(S / 2 + (y - _cy) * .86)) for x, y in _R]

def poly(p, d=(0, 0)):
    return "M" + " L".join(f"{x + d[0]:.0f},{y + d[1]:.0f}" for x, y in p) + " Z"

def sombra(p, cor, v=(700, 700)):
    # cada pedaço é um <path> próprio: dentro de um caminho só, pedaços com sentidos opostos se cancelavam (listras)
    partes = [poly(p, v)]
    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        partes.append(f"M{a[0]},{a[1]} L{b[0]},{b[1]} L{b[0]+v[0]},{b[1]+v[1]} L{a[0]+v[0]},{a[1]+v[1]} Z")
    return "".join(f'<path d="{d}" fill="{cor}" stroke="{cor}" stroke-width="56" stroke-linejoin="round"/>' for d in partes)

SQ = squircle()

def svg(nome, fundo, raio_de, raio_ate, sombra_cor, sombra_op, borda, brilho_op, extra=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}">
  <defs>
    <clipPath id="sq"><path d="{SQ}"/></clipPath>
    {fundo}
    <linearGradient id="raio" x1="0.2" y1="0" x2="0.75" y2="1">
      <stop offset="0" stop-color="{raio_de}"/><stop offset="1" stop-color="{raio_ate}"/>
    </linearGradient>
    <linearGradient id="somb" x1="0.3" y1="0.3" x2="1" y2="1">
      <stop offset="0" stop-color="#fff" stop-opacity="1"/><stop offset="1" stop-color="#fff" stop-opacity="0"/>
    </linearGradient>
    <mask id="msomb"><rect width="{S}" height="{S}" fill="url(#somb)"/></mask>
    <linearGradient id="brilho" x1="0" y1="0" x2="0.6" y2="0.7">
      <stop offset="0" stop-color="#fff" stop-opacity="{brilho_op}"/><stop offset="1" stop-color="#fff" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <g clip-path="url(#sq)">
    <rect width="{S}" height="{S}" fill="url(#fundo)"/>
    {extra}
    <g mask="url(#msomb)" opacity="{sombra_op}">
      {sombra(RAIO, sombra_cor)}
    </g>
    <rect width="{S}" height="{S}" fill="url(#brilho)"/>
  </g>
  <path d="{poly(RAIO)}" fill="url(#raio)" stroke="url(#raio)" stroke-width="56" stroke-linejoin="round"/>
  <path d="{SQ}" fill="none" stroke="{borda}" stroke-width="6"/>
</svg>
'''

V = {
  # A: azul do site, como a 1ª referência
  "a-azul": svg("a",
    '<linearGradient id="fundo" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#7EA8FF"/><stop offset=".45" stop-color="#548CFF"/><stop offset="1" stop-color="#2346C8"/></linearGradient>',
    "#FFFFFF", "#B9D0FF", "#0B1E6B", .38, "rgba(255,255,255,.28)", .35),
  # B: preto com brilho azul, como os escuros da 2ª referência
  "b-noite": svg("b",
    '<radialGradient id="fundo" cx=".78" cy=".85" r=".9"><stop offset="0" stop-color="#548CFF"/><stop offset=".38" stop-color="#1C2F73"/><stop offset=".75" stop-color="#07091A"/><stop offset="1" stop-color="#050505"/></radialGradient>',
    "#FFFFFF", "#CFDDFF", "#000000", .55, "rgba(255,255,255,.18)", .12),
  # C: branco com raio azul, como o ícone branco da 2ª referência (lê melhor pequeno em fundo claro)
  "c-dia": svg("c",
    '<linearGradient id="fundo" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#E7EDF7"/></linearGradient>',
    "#6E9DFF", "#2F63E6", "#548CFF", .22, "rgba(5,5,5,.08)", .0),
}
for k, s in V.items():
    (AQUI / f"icone-{k}.svg").write_text(s, "utf-8")
print("ok", list(V))

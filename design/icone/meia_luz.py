"""Ícone final: meia-luz com granulação (combina com a ilustração pontilhada da ponte no site).
Saídas: icone-meia-luz.svg (grande, com grão) e favicon-meia-luz.svg (sem grão: em 16–32 px o grão vira borrão)."""
import math
from pathlib import Path

S = 1024
AQUI = Path(__file__).parent

def squircle(n=5.0, r=S / 2 - 8, c=S / 2, pts=240):
    p = []
    for i in range(pts):
        t = 2 * math.pi * i / pts
        ct, st = math.cos(t), math.sin(t)
        p.append(f"{c + r * math.copysign(abs(ct) ** (2 / n), ct):.1f},{c + r * math.copysign(abs(st) ** (2 / n), st):.1f}")
    return "M" + " L".join(p) + " Z"
SQ = squircle()

Z = [(572, 140), (482, 492), (558, 532), (456, 884)]
zz = "M" + " L".join(f"{x},{y}" for x, y in Z)
esq = "M0,0 L572,0 " + " ".join(f"L{x},{y}" for x, y in Z) + " L456,1024 L0,1024 Z"
dir_ = "M1024,0 L572,0 " + " ".join(f"L{x},{y}" for x, y in Z) + " L456,1024 L1024,1024 Z"

def svg(grao: bool, cheio: bool = False) -> str:
    """cheio=True: sem o recorte squircle (o celular aplica a própria máscara)."""
    g = lambda forca, freq, sem: f'''<filter id="grao{sem}" x="0" y="0" width="100%" height="100%">
  <feTurbulence type="fractalNoise" baseFrequency="{freq}" numOctaves="3" seed="{sem}" stitchTiles="stitch"/>
  <feColorMatrix type="saturate" values="0"/>
  <feComponentTransfer><feFuncR type="linear" slope="2.6" intercept="-0.8"/><feFuncG type="linear" slope="2.6" intercept="-0.8"/><feFuncB type="linear" slope="2.6" intercept="-0.8"/><feFuncA type="linear" slope="0" intercept="{forca}"/></feComponentTransfer>
</filter>'''
    defs = f'''<clipPath id="sq"><path d="{SQ}"/></clipPath>
<linearGradient id="fundo" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#8DB3FF"/><stop offset=".48" stop-color="#548CFF"/><stop offset="1" stop-color="#1A36A8"/></linearGradient>
<radialGradient id="halo" cx=".36" cy=".45" r=".5"><stop offset="0" stop-color="#E8F0FF" stop-opacity=".75"/><stop offset=".55" stop-color="#9DBDFF" stop-opacity=".25"/><stop offset="1" stop-color="#548CFF" stop-opacity="0"/></radialGradient>
<linearGradient id="acesa" x1=".1" y1="0" x2=".7" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset=".6" stop-color="#E3ECFF"/><stop offset="1" stop-color="#AFC7FF"/></linearGradient>
<linearGradient id="apagada" x1=".2" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1B2A6B"/><stop offset="1" stop-color="#060A1F"/></linearGradient>
<linearGradient id="brilho" x1="0" y1="0" x2=".6" y2=".7"><stop offset="0" stop-color="#fff" stop-opacity=".28"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<filter id="somb" x="-30%" y="-30%" width="160%" height="160%"><feDropShadow dx="0" dy="24" stdDeviation="28" flood-color="#06103A" flood-opacity=".5"/></filter>
<mask id="corte"><rect width="1024" height="1024" fill="#000"/><circle cx="512" cy="512" r="300" fill="#fff"/>
<path d="{zz}" stroke="#000" stroke-width="58" stroke-linejoin="round" stroke-linecap="round" fill="none"/></mask>
{g(.38, .9, 3) if grao else ""}{g(.5, 1.2, 7) if grao else ""}'''
    grao_fundo = '<rect width="1024" height="1024" filter="url(#grao3)" style="mix-blend-mode:soft-light"/>' if grao else ""
    grao_moeda = '<rect width="1024" height="1024" filter="url(#grao7)" style="mix-blend-mode:soft-light" opacity=".9" mask="url(#corte)"/>' if grao else ""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}"><defs>{defs}</defs>
<g{"" if cheio else ' clip-path="url(#sq)"'}>
  <rect width="1024" height="1024" fill="url(#fundo)"/>
  <rect width="1024" height="1024" fill="url(#halo)"/>
  <rect width="1024" height="1024" fill="url(#brilho)"/>
  {grao_fundo}
  <g mask="url(#corte)" filter="url(#somb)">
    <path d="{esq}" fill="url(#acesa)"/>
    <path d="{dir_}" fill="url(#apagada)" fill-opacity=".85"/>
  </g>
  {grao_moeda}
</g>
{"" if cheio else f'<path d="{SQ}" fill="none" stroke="rgba(255,255,255,.24)" stroke-width="6"/>'}</svg>
'''

(AQUI / "icone-meia-luz.svg").write_text(svg(True), "utf-8")
(AQUI / "favicon-meia-luz.svg").write_text(svg(False), "utf-8")
(AQUI / "app-meia-luz.svg").write_text(svg(True, cheio=True), "utf-8")

# para o site: favicon liso + manifesto; os PNG (180/192/512) saem de app-meia-luz.svg via navegador (render_png.sh)
SITE = AQUI.parents[1] / "site"
(SITE / "icone.svg").write_text(svg(False), "utf-8")
(SITE / "manifest.webmanifest").write_text("""{
  "name": "Luz Manaus · Vai faltar luz hoje?",
  "short_name": "Luz Manaus",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#FFFFFF",
  "theme_color": "#548CFF",
  "icons": [
    {"src": "/icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
    {"src": "/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    {"src": "/icone.svg", "sizes": "any", "type": "image/svg+xml"}
  ]
}
""", "utf-8")
print("ok")

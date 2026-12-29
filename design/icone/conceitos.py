"""Conceitos de ícone com ideia própria do site (não o raio genérico)."""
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

FUNDOS = {
 "azul": '<linearGradient id="fundo" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#86AEFF"/><stop offset=".5" stop-color="#548CFF"/><stop offset="1" stop-color="#1F3FBF"/></linearGradient>',
 "noite": '<radialGradient id="fundo" cx=".8" cy=".9" r="1"><stop offset="0" stop-color="#3D6BE0"/><stop offset=".35" stop-color="#16245E"/><stop offset=".75" stop-color="#070915"/><stop offset="1" stop-color="#050505"/></radialGradient>',
}
VIDRO = '''<linearGradient id="vidro" x1="0.15" y1="0" x2="0.8" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#BFD3FF"/></linearGradient>
<linearGradient id="apagado" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#16214F"/><stop offset="1" stop-color="#050505"/></linearGradient>
<linearGradient id="brilho" x1="0" y1="0" x2="0.6" y2="0.7"><stop offset="0" stop-color="#fff" stop-opacity=".30"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<filter id="somb" x="-30%" y="-30%" width="160%" height="160%"><feDropShadow dx="0" dy="22" stdDeviation="26" flood-color="#06103A" flood-opacity=".45"/></filter>'''

def icone(fundo, corpo, defs=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}"><defs>
<clipPath id="sq"><path d="{SQ}"/></clipPath>{FUNDOS[fundo]}{VIDRO}{defs}</defs>
<g clip-path="url(#sq)"><rect width="{S}" height="{S}" fill="url(#fundo)"/><rect width="{S}" height="{S}" fill="url(#brilho)"/>
{corpo}</g><path d="{SQ}" fill="none" stroke="rgba(255,255,255,.22)" stroke-width="6"/></svg>'''

# 1. MEIA-LUZ: um círculo partido; metade acesa, metade apagada; o corte entre elas desenha o raio no vazio
Z = [(572, 140), (482, 492), (558, 532), (456, 884)]
zz = "M" + " L".join(f"{x},{y}" for x, y in Z)
esq = "M0,0 L560,0 " + " ".join(f"L{x},{y}" for x, y in Z) + " L468,1024 L0,1024 Z"
dir_ = "M1024,0 L560,0 " + " ".join(f"L{x},{y}" for x, y in Z) + " L468,1024 L1024,1024 Z"
meia = icone("azul", f'''
<mask id="corte"><rect width="1024" height="1024" fill="#000"/><circle cx="512" cy="512" r="300" fill="#fff"/>
<path d="{zz}" stroke="#000" stroke-width="58" stroke-linejoin="round" stroke-linecap="round" fill="none"/></mask>
<g mask="url(#corte)" filter="url(#somb)">
  <path d="{esq}" fill="url(#vidro)"/>
  <path d="{dir_}" fill="url(#apagado)" fill-opacity=".82"/>
</g>
<circle cx="512" cy="512" r="300" fill="none" stroke="rgba(255,255,255,.35)" stroke-width="4" mask="url(#corte)"/>''')

# 2. PONTE: o arco da Ponte Rio Negro, com uma luz no alto (a ilustração do site virando marca)
arco = "M262,790 C262,420 372,236 512,236 C652,236 762,420 762,790"
ponte = icone("noite", f'''
<g filter="url(#somb)">
  <path d="{arco}" fill="none" stroke="url(#vidro)" stroke-width="92" stroke-linecap="round"/>
  <rect x="170" y="640" width="684" height="62" rx="31" fill="url(#vidro)"/>
</g>
{"".join(f'<line x1="{512 + dx*0.0:.0f}" y1="330" x2="{512+dx}" y2="640" stroke="rgba(255,255,255,.55)" stroke-width="8" stroke-linecap="round"/>' for dx in (-200,-120,-50,50,120,200))}
<circle cx="512" cy="236" r="40" fill="#fff"/><circle cx="512" cy="236" r="110" fill="url(#halo)"/>''',
 '<radialGradient id="halo"><stop offset="0" stop-color="#9FC0FF" stop-opacity=".9"/><stop offset="1" stop-color="#548CFF" stop-opacity="0"/></radialGradient>')

# 3. CASAS: 3×3 casinhas acesas, uma apagada (o bloco "de cada 100 casas" do site)
def casa(x, y, w, cor):
    h = w * 1.02; t = w * .42
    return (f'<path d="M{x},{y+t} L{x+w/2},{y} L{x+w},{y+t} L{x+w},{y+h} L{x},{y+h} Z" fill="{cor}" '
            f'stroke="{cor}" stroke-width="22" stroke-linejoin="round"/>')
w, gap = 172, 66
x0 = (S - (3 * w + 2 * gap)) / 2; y0 = x0 - 12
cs = "".join(casa(x0 + c * (w + gap), y0 + r * (w * 1.02 + gap), w, "url(#apagado)" if (r, c) == (1, 2) else "url(#vidro)")
             for r in range(3) for c in range(3))
casas = icone("azul", f'<g filter="url(#somb)">{cs}</g>')

# 4. PÉTALAS DE LUZ: luz feita de 6 pétalas macias (como a flor da referência), uma apagada
pet = []
for i in range(6):
    a = -90 + i * 60
    cor = "url(#apagado)" if i == 2 else "url(#vidro)"
    pet.append(f'<g transform="rotate({a} 512 512)"><path d="M512,500 C600,500 690,470 730,420 C770,370 760,300 700,282 C640,264 560,330 520,420 C505,455 500,485 512,500 Z" fill="{cor}"/></g>')
petalas = icone("noite", f'<g filter="url(#somb)">{"".join(pet)}</g><circle cx="512" cy="512" r="34" fill="#fff"/>')

meia_n = meia.replace(FUNDOS["azul"], FUNDOS["noite"])
casas_n = casas.replace(FUNDOS["azul"], FUNDOS["noite"])
for k, s in {"1-meia-luz": meia, "1-meia-luz-noite": meia_n, "2-ponte": ponte, "3-casas": casas, "3-casas-noite": casas_n, "4-petalas": petalas}.items():
    (AQUI / f"conceito-{k}.svg").write_text(s, "utf-8")
print("ok")

"""Gera site/vercel.json com os cabeçalhos de segurança do site.

A CSP (Content-Security-Policy) diz ao navegador de onde a página pode carregar código e para onde pode mandar
dados. Se alguém conseguir injetar um <script> (ou se uma biblioteca for adulterada), o navegador recusa rodar
e recusa mandar dados para fora da lista. Os scripts embutidos na página entram pelo hash (sha256) do texto,
então rodar este script de novo sempre que mudar um <script> embutido do index.html (o teste avisa).

    python pipeline/seguranca_site.py
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SITE = RAIZ / "site"

# para onde a página pode mandar pedidos (o endereço digitado vai só para Nominatim/ViaCEP)
CONEXOES = ["'self'", "https://api.open-meteo.com", "https://nominatim.openstreetmap.org", "https://viacep.com.br"]


def hashes_embutidos(html: str) -> list[str]:
    corpos = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
    return [f"'sha256-{base64.b64encode(hashlib.sha256(c.encode('utf-8')).digest()).decode()}'" for c in corpos]


def csp(html: str) -> str:
    regras = {
        "default-src": ["'none'"],
        "script-src": ["'self'", "https://cdnjs.cloudflare.com", *hashes_embutidos(html)],
        "style-src": ["'self'", "'unsafe-inline'", "https://fonts.googleapis.com"],   # estilos não rodam código
        "font-src": ["https://fonts.gstatic.com"],
        "img-src": ["'self'", "data:"],
        "connect-src": CONEXOES,
        "manifest-src": ["'self'"],
        "base-uri": ["'none'"],
        "form-action": ["'none'"],
        "frame-ancestors": ["'none'"],
        "object-src": ["'none'"],
    }
    return "; ".join(f"{k} {' '.join(v)}" for k, v in regras.items()) + "; upgrade-insecure-requests"


def config(html: str) -> dict:
    comuns = [
        {"key": "X-Content-Type-Options", "value": "nosniff"},
        {"key": "Strict-Transport-Security", "value": "max-age=63072000; includeSubDomains"},
        {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
        {"key": "Cross-Origin-Opener-Policy", "value": "same-origin"},
    ]
    return {
        "$schema": "https://openapi.vercel.sh/vercel.json",
        "headers": [
            {"source": "/(.*)", "headers": comuns + [
                {"key": "Content-Security-Policy", "value": csp(html)},
                {"key": "X-Frame-Options", "value": "DENY"},
                {"key": "Permissions-Policy",
                 "value": "geolocation=(self), camera=(), microphone=(), payment=(), usb=()"},
            ]},
            {"source": "/api/(.*)", "headers": [
                {"key": "Content-Security-Policy", "value": "default-src 'none'; frame-ancestors 'none'"},
                {"key": "Cross-Origin-Resource-Policy", "value": "same-origin"},
            ]},
        ],
    }


def main() -> None:
    html = (SITE / "index.html").read_text("utf-8")
    (SITE / "vercel.json").write_text(json.dumps(config(html), ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"site/vercel.json: {len(hashes_embutidos(html))} scripts embutidos na CSP")


if __name__ == "__main__":
    main()

"""Baixa a chuva dos pluviômetros automáticos do CEMADEN em Manaus (12 estações, desde ago/2018).

Fonte: PED, Plataforma de Entrega de Dados do CEMADEN (conta grátis; CEMADEN_EMAIL e CEMADEN_SENHA no .env).
Citação obrigatória: "Dados da Rede Observacional do Cemaden/MCTIC".

Como o serviço funciona (descoberto em 2026-12-29, conferido com um mês):
  1. POST sgaa.../controle-token/tokens {email, password} → token (temporário)
  2. GET  sws.../controle-agendamento/pcds-dados-historicos?datainicio=AAAAMMddHHmm&datafim=...&rede=11
          &codibge=1302603&tipoestacao=1  → {"id": n}   (pedido agendado; 1 mês fica pronto em ~30 s)
  3. GET  sws.../controle-agendamento/agendamentos → status CONCLUIDA + link de um zip (fica 30 dias no ar)
  Limite: 12 pedidos por minuto (passou disso, a conta fica bloqueada um tempo). Aqui: no máximo 1 a cada 6 s.

Dados: cada leitura vem em dois sensores. 10 = chuva em mm no intervalo (é a que usamos);
240 = intensidade em mm/h. Sem chuva a estação manda 1 leitura por hora (valor 0); com chuva, a cada 10 min.
Então uma hora SEM nenhuma leitura é falta de dado, nunca "não choveu".

Bruto:       data/bruto/cemaden/mes/AAAA-MM.zip (intocado) + manifest.sha256 + estacoes_manaus.json
Padronizado: data/padronizado/cemaden_leituras.parquet (estacao, hora_leitura, mm)
    python pipeline/baixar_cemaden.py                 # 2018-08 até o mês atual (só o que falta)
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import time
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[1]
BRUTO = RAIZ / "data/bruto/cemaden"
MES = BRUTO / "mes"
SAIDA = RAIZ / "data/padronizado/cemaden_leituras.parquet"
TOKEN_URL = "https://sgaa.cemaden.gov.br/SGAA/rest/controle-token/tokens"
WS = "https://sws.cemaden.gov.br/PED/rest/"
MANAUS = "1302603"
INICIO = "2018-08"
INTERVALO_S = 6.0                      # 10 pedidos/min, abaixo do limite de 12
SENSOR_CHUVA = 10


def ler_env() -> dict:
    env = {}
    for linha in (RAIZ / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z_]+)=(.*)$", linha.strip())
        if m:
            env[m[1]] = m[2].strip().strip("'\"")
    if not env.get("CEMADEN_EMAIL") or not env.get("CEMADEN_SENHA"):
        raise SystemExit("PARADO: preencha CEMADEN_EMAIL e CEMADEN_SENHA no .env")
    return env


class Ped:
    def __init__(self):
        self._ultimo = 0.0
        env = ler_env()
        r = self._pedir("post", TOKEN_URL, json={"email": env["CEMADEN_EMAIL"], "password": env["CEMADEN_SENHA"]})
        if r.status_code != 200:
            raise SystemExit(f"PARADO: login no CEMADEN recusado ({r.status_code}). Confira o .env.")
        self.h = {"token": r.json()["token"]}

    def _pedir(self, metodo, url, **kw):
        espera = INTERVALO_S - (time.monotonic() - self._ultimo)
        if espera > 0:
            time.sleep(espera)
        self._ultimo = time.monotonic()
        return getattr(requests, metodo)(url, timeout=120, **kw)

    def get(self, caminho, **params):
        r = self._pedir("get", WS + caminho, params=params, headers=self.h)
        if r.status_code == 429 or "bloque" in r.text.lower():
            raise SystemExit("PARADO: o CEMADEN bloqueou por excesso de pedidos; rode de novo daqui a alguns minutos.")
        return r


def meses_que_faltam(ate: pd.Period) -> list[pd.Period]:
    feitos = {p.stem for p in MES.glob("*.zip")}
    atual = pd.Period(date.today(), "M")
    # o mês atual (e o anterior, que pode chegar atrasado) é sempre baixado de novo
    return [p for p in pd.period_range(INICIO, ate, freq="M") if str(p) not in feitos or p >= atual - 1]


def baixar(ped: Ped, meses: list[pd.Period]) -> None:
    pedidos = {}
    for p in meses:
        fim = (p.end_time.floor("min")).strftime("%Y%m%d%H%M")
        r = ped.get("controle-agendamento/pcds-dados-historicos", datainicio=p.start_time.strftime("%Y%m%d%H%M"),
                    datafim=fim, rede="11", codibge=MANAUS, tipoestacao="1", arquivo="JSON", formato="JSON")
        if r.status_code != 200 or "id" not in r.text:
            raise SystemExit(f"PARADO: agendamento de {p} recusado: {r.status_code} {r.text[:200]}")
        pedidos[r.json()["id"]] = p
        print(f"agendado {p} (pedido {r.json()['id']})", flush=True)
    MES.mkdir(parents=True, exist_ok=True)
    prazo = time.monotonic() + 3600
    while pedidos and time.monotonic() < prazo:
        lista = ped.get("controle-agendamento/agendamentos").json()
        for ag in lista:
            if ag["id"] in pedidos and ag["status"]["description"] == "CONCLUIDA" and ag.get("link"):
                p = pedidos.pop(ag["id"])
                z = requests.get(ag["link"], timeout=300)
                z.raise_for_status()
                zipfile.ZipFile(io.BytesIO(z.content)).testzip()
                (MES / f"{p}.zip").write_bytes(z.content)
                print(f"baixado {p}: {len(z.content) / 1e6:.1f} MB", flush=True)
            elif ag["id"] in pedidos and ag["status"]["description"] not in ("PENDENTE", "PROCESSANDO", "CONCLUIDA"):
                raise SystemExit(f"PARADO: pedido {ag['id']} ({pedidos[ag['id']]}) terminou como {ag['status']['description']}")
        if pedidos:
            time.sleep(30)
    if pedidos:
        raise SystemExit(f"PARADO: {len(pedidos)} pedidos não ficaram prontos em 1 h: {sorted(map(str, pedidos.values()))}")


def padronizar() -> pd.DataFrame:
    partes = []
    for arq in sorted(MES.glob("*.zip")):
        z = zipfile.ZipFile(arq)
        for nome in z.namelist():
            d = pd.DataFrame(json.loads(z.read(nome).decode("utf-8")))
            if len(d):
                partes.append(d[d.id_sensor == SENSOR_CHUVA][["codestacao", "datahora", "valor"]])
    d = pd.concat(partes, ignore_index=True)
    d = d.rename(columns={"codestacao": "estacao", "datahora": "hora_leitura", "valor": "mm"})
    d["hora_leitura"] = pd.to_datetime(d.hora_leitura)          # UTC, como o CEMADEN entrega
    d = d.drop_duplicates(["estacao", "hora_leitura"]).sort_values(["estacao", "hora_leitura"]).reset_index(drop=True)
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    d.to_parquet(SAIDA, index=False)
    (BRUTO / "manifest.sha256").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()} *{p.relative_to(BRUTO).as_posix()}\n"
        for p in sorted(BRUTO.rglob("*")) if p.is_file() and p.name != "manifest.sha256"), "utf-8")
    return d


def main(ate: str | None) -> None:
    ped = Ped()
    est = ped.get("pcds-cadastro/dados-cadastrais", codibge=MANAUS, formato="JSON")
    BRUTO.mkdir(parents=True, exist_ok=True)
    (BRUTO / "estacoes_manaus.json").write_text(est.text, encoding="utf-8")
    faltam = meses_que_faltam(pd.Period(ate or date.today(), "M"))
    print(f"{len(faltam)} meses para pedir", flush=True)
    for i in range(0, len(faltam), 20):            # em lotes, para não acumular pedidos demais na fila
        baixar(ped, faltam[i:i + 20])
    d = padronizar()
    print(f"{len(d)} leituras de chuva, {d.estacao.nunique()} estações, {d.hora_leitura.min()} a {d.hora_leitura.max()} -> {SAIDA}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ate", help="último mês, AAAA-MM (padrão: mês atual)")
    main(ap.parse_args().ate)

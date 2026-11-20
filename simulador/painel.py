"""Painel das Máquinas: página web do simulador com os botões de cada máquina.

Representa o painel físico ao lado de cada máquina (chave liga/desliga, emergência,
endereço Modbus...). Roda no processo do simulador, numa porta própria, e é separado do
supervisório de propósito: o supervisório só lê; comando, só na máquina.

Os handlers são `async def` de propósito: rodam no mesmo laço de eventos que avança a
linha e atende o Modbus, então mexem no modelo sem disputa entre threads.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from simulador import controle
from simulador.modelo import Linha

PAGINA = Path(__file__).resolve().parent / "painel_web"
FONTES = Path(__file__).resolve().parent.parent / "web" / "fontes"


class Booleano(BaseModel):
    valor: bool


class Inteiro(BaseModel):
    valor: int


class Texto(BaseModel):
    valor: str


def criar_painel(linha: Linha, info: dict | None = None) -> FastAPI:
    """`info`: dados fixos para exibir (porta Modbus, velocidade, endereço do supervisório)."""
    app = FastAPI(title="Painel das Máquinas", docs_url="/api/docs", redoc_url=None)
    info = info or {}

    def responder() -> dict:
        return {**controle.estado(linha), "info": info}

    def executar(numero: int, acao, *args) -> dict:
        try:
            acao(linha, controle.maquina(linha, numero), *args)
        except controle.ErroComando as erro:
            status = 404 if "Não existe a máquina" in str(erro) else 422
            raise HTTPException(status, str(erro)) from None
        return responder()

    @app.get("/api/estado")
    async def estado():
        return responder()

    @app.post("/api/maquinas/{numero}/ligada")
    async def ligada(numero: int, corpo: Booleano):
        return executar(numero, controle.ligar, corpo.valor)

    @app.post("/api/maquinas/{numero}/emergencia")
    async def emergencia(numero: int, corpo: Booleano):
        return executar(numero, controle.emergencia, corpo.valor)

    @app.post("/api/maquinas/{numero}/falha")
    async def falha(numero: int, corpo: Inteiro):
        return executar(numero, controle.falha, corpo.valor)

    @app.post("/api/maquinas/{numero}/reparar")
    async def reparar(numero: int):
        return executar(numero, controle.reparar)

    @app.post("/api/maquinas/{numero}/cabo")
    async def cabo(numero: int, corpo: Booleano):
        return executar(numero, controle.cabo, corpo.valor)

    @app.post("/api/maquinas/{numero}/endereco")
    async def endereco(numero: int, corpo: Inteiro):
        return executar(numero, controle.endereco, corpo.valor)

    @app.post("/api/cenario")
    async def cenario(corpo: Texto):
        try:
            controle.cenario(linha, corpo.valor)
        except controle.ErroComando as erro:
            raise HTTPException(422, str(erro)) from None
        return responder()

    app.mount("/fontes", StaticFiles(directory=FONTES), name="fontes")
    app.mount("/", StaticFiles(directory=PAGINA, html=True), name="painel")
    return app

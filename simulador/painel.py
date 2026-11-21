"""Painel das Máquinas: página web do simulador com os botões de cada máquina.

Representa o painel físico ao lado de cada máquina (chave liga/desliga, emergência,
endereço Modbus...). Roda no processo do simulador, numa porta própria, e é separado do
supervisório de propósito: o supervisório só lê; comando, só na máquina.

Os handlers são `async def` de propósito: rodam no mesmo laço de eventos que avança a
linha e atende o Modbus, então mexem no modelo sem disputa entre threads.

Acesso: sem PIN o simulador só escuta em 127.0.0.1 (o painel abre apenas no próprio
computador). Com PIN ele abre para a rede (tablet do grupo) e todo comando exige o PIN no
cabeçalho `X-PIN`. Ver o estado continua livre: é só leitura.
"""

from __future__ import annotations

import secrets
import time
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from simulador import controle
from simulador.modelo import Linha

PAGINA = Path(__file__).resolve().parent / "painel_web"
FONTES = Path(__file__).resolve().parent.parent / "web" / "fontes"

MAX_TENTATIVAS = 5  # PIN errado seguidas, por aparelho, antes de bloquear
BLOQUEIO_S = 30  # 4 dígitos = 10 000 combinações: com o bloqueio, testar todas leva dias


def pin_valido(pin: str) -> bool:
    return pin.isdigit() and 4 <= len(pin) <= 8


class GuardaPin:
    """Confere o PIN dos comandos e bloqueia por um tempo o aparelho que erra demais."""

    def __init__(self, pin: str | None, relogio=time.monotonic):
        self.pin = pin
        self.relogio = relogio
        self.erros: dict[str, int] = {}
        self.bloqueado_ate: dict[str, float] = {}

    def conferir(self, cliente: str, tentativa: str | None) -> None:
        if self.pin is None:
            return
        agora = self.relogio()
        ate = self.bloqueado_ate.get(cliente, 0)
        if agora < ate:
            raise HTTPException(429, f"Muitas tentativas erradas. Tente de novo em {ate - agora:.0f} s.")
        if tentativa is not None and secrets.compare_digest(tentativa.encode(), self.pin.encode()):
            self.erros.pop(cliente, None)
            return
        if tentativa:  # PIN ausente não conta como tentativa (página recém-aberta)
            self.erros[cliente] = self.erros.get(cliente, 0) + 1
            if self.erros[cliente] >= MAX_TENTATIVAS:
                self.erros.pop(cliente)
                self.bloqueado_ate[cliente] = agora + BLOQUEIO_S
                raise HTTPException(429, f"Muitas tentativas erradas. Tente de novo em {BLOQUEIO_S} s.")
        raise HTTPException(401, "PIN incorreto." if tentativa else "Este painel pede PIN.")


class Booleano(BaseModel):
    valor: bool


class Inteiro(BaseModel):
    valor: int


class Texto(BaseModel):
    valor: str


def criar_painel(linha: Linha, info: dict | None = None, pin: str | None = None, relogio=time.monotonic) -> FastAPI:
    """`info`: dados fixos para exibir (porta Modbus, velocidade, endereço do supervisório).
    `pin`: se dado, todo comando exige o cabeçalho `X-PIN` com ele."""
    app = FastAPI(title="Painel das Máquinas", docs_url="/api/docs", redoc_url=None)
    info = info or {}
    guarda = GuardaPin(pin, relogio)

    def exigir_pin(request: Request, x_pin: str | None = Header(None)) -> None:
        guarda.conferir(request.client.host if request.client else "?", x_pin)

    protegido = [Depends(exigir_pin)]

    def responder() -> dict:
        return {**controle.estado(linha), "info": info, "pin_exigido": pin is not None}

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

    @app.post("/api/pin", dependencies=protegido)
    async def conferir_pin():
        """A página confere o PIN digitado antes de guardá-lo (sem PIN configurado, sempre ok)."""
        return {"ok": True}

    @app.post("/api/maquinas/{numero}/ligada", dependencies=protegido)
    async def ligada(numero: int, corpo: Booleano):
        return executar(numero, controle.ligar, corpo.valor)

    @app.post("/api/maquinas/{numero}/emergencia", dependencies=protegido)
    async def emergencia(numero: int, corpo: Booleano):
        return executar(numero, controle.emergencia, corpo.valor)

    @app.post("/api/maquinas/{numero}/falha", dependencies=protegido)
    async def falha(numero: int, corpo: Inteiro):
        return executar(numero, controle.falha, corpo.valor)

    @app.post("/api/maquinas/{numero}/reparar", dependencies=protegido)
    async def reparar(numero: int):
        return executar(numero, controle.reparar)

    @app.post("/api/maquinas/{numero}/cabo", dependencies=protegido)
    async def cabo(numero: int, corpo: Booleano):
        return executar(numero, controle.cabo, corpo.valor)

    @app.post("/api/maquinas/{numero}/endereco", dependencies=protegido)
    async def endereco(numero: int, corpo: Inteiro):
        return executar(numero, controle.endereco, corpo.valor)

    @app.post("/api/cenario", dependencies=protegido)
    async def cenario(corpo: Texto):
        try:
            controle.cenario(linha, corpo.valor)
        except controle.ErroComando as erro:
            raise HTTPException(422, str(erro)) from None
        return responder()

    app.mount("/fontes", StaticFiles(directory=FONTES), name="fontes")
    app.mount("/", StaticFiles(directory=PAGINA, html=True), name="painel")
    return app

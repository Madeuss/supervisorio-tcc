"""Acesso ao barramento Modbus RTU, restrito às funções de leitura.

Somente leitura: tudo passa por `LeitorModbus`, que só expõe FC02 e FC04 (o mapa não usa
FC01/FC03). Não existe caminho no código para 05, 06, 15 ou 16.
"""

from __future__ import annotations

import logging
import socket
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from pymodbus import FramerType, ModbusException
from pymodbus.client import ModbusSerialClient
from serial import SerialException, serial_for_url

import mapa

log = logging.getLogger("coletor")


class _ClienteRFC2217(ModbusSerialClient):
    """Abre a serial virtual do Wokwi sem o write_timeout rejeitado pelo PySerial."""

    def connect(self) -> bool:
        if not self.connected:
            params = self.comm_params
            try:
                self.socket = serial_for_url(
                    params.host,
                    baudrate=params.baudrate,
                    bytesize=params.bytesize,
                    parity=params.parity,
                    stopbits=params.stopbits,
                    timeout=params.timeout_connect,
                )
            except SerialException as erro:
                log.debug("Falha na conexão RFC2217 com %s: %s", params.host, erro)
        return self.connected


class LeitorModbus:
    """Mestre RTU. Se a porta cair (adaptador USB solto, simulador reiniciado), reabre sozinho."""

    def __init__(self, porta: str, baudrate: int = mapa.BAUDRATE, timeout: float = 0.15,
                 intervalo_reconexao: float = 1.0):
        self.porta = porta
        self._intervalo_reconexao = intervalo_reconexao
        self._ultima_tentativa = -float("inf")
        self._estava_conectado: bool | None = None
        cliente_serial = _ClienteRFC2217 if porta.startswith("rfc2217://") else ModbusSerialClient
        self._cliente = cliente_serial(
            port=porta,
            framer=FramerType.RTU,
            baudrate=baudrate,
            parity=mapa.PARIDADE,
            bytesize=mapa.BITS_DADOS,
            stopbits=mapa.BITS_PARADA,
            timeout=timeout,
            retries=0,  # num barramento com 5 escravos, repetir atrasa a varredura inteira
        )

    @property
    def conectado(self) -> bool:
        return self._cliente.connected

    def _porta_tcp_responde(self) -> bool:
        """Nas portas virtuais, testa o TCP antes: no Windows, conectar numa porta fechada
        trava ~2 s, o que estouraria a varredura de 1 s. Porta serial não precisa disso."""
        if not self.porta.startswith(("socket://", "rfc2217://")):
            return True
        destino = urlsplit(self.porta)
        try:
            with socket.create_connection((destino.hostname, destino.port), timeout=0.3):
                return True
        except OSError:
            return False

    def iniciar_varredura(self) -> bool:
        """Chamado uma vez por varredura: reabre a porta se ela caiu. Retorna se está conectado."""
        if not self._cliente.connected:
            agora = time.monotonic()
            if agora - self._ultima_tentativa >= self._intervalo_reconexao:
                self._ultima_tentativa = agora
                if self._porta_tcp_responde():
                    self._cliente.connect()
        conectado = self._cliente.connected
        if conectado != self._estava_conectado:
            if conectado:
                log.warning("porta %s aberta", self.porta)
            else:
                log.warning("porta %s indisponível; tentando de novo a cada %.0f s",
                            self.porta, self._intervalo_reconexao)
            self._estava_conectado = conectado
        return conectado

    def fechar(self) -> None:
        self._cliente.close()

    def _ler(self, funcao, endereco: int, quantidade: int, escravo: int):
        if not self._cliente.connected:  # caiu nesta varredura: as demais leituras falham na hora
            return None
        try:
            resp = funcao(endereco, count=quantidade, device_id=escravo)
        except ModbusException:  # timeout, CRC ruim, conexão perdida
            return None
        return None if resp.isError() else resp

    def ler_entradas_discretas(self, escravo: int, endereco: int, quantidade: int) -> list[bool] | None:
        resp = self._ler(self._cliente.read_discrete_inputs, endereco, quantidade, escravo)  # FC02
        return None if resp is None else resp.bits[:quantidade]

    def ler_registradores_entrada(self, escravo: int, endereco: int, quantidade: int) -> list[int] | None:
        resp = self._ler(self._cliente.read_input_registers, endereco, quantidade, escravo)  # FC04
        return None if resp is None else resp.registers


@dataclass
class Leitura:
    """O que veio de uma máquina numa varredura. `entradas is None` = não respondeu."""

    escravo: int
    entradas: list[bool] | None
    contador: int | None = None
    refugo: int | None = None
    codigo_falha: int | None = None

    @property
    def ok(self) -> bool:
        return self.entradas is not None and self.contador is not None


def ler_maquina(leitor, escravo: int) -> Leitura:
    """Lê entradas discretas e registradores de entrada de um escravo (2 requisições)."""
    entradas = leitor.ler_entradas_discretas(escravo, 0, mapa.N_ENTRADAS_DISCRETAS)
    if entradas is None:
        return Leitura(escravo, None)
    regs = leitor.ler_registradores_entrada(escravo, 0, mapa.N_REGISTRADORES_ENTRADA)
    if regs is None:  # respondeu às entradas e caiu em seguida: conta como falha de leitura
        return Leitura(escravo, None)
    return Leitura(
        escravo,
        entradas,
        contador=(regs[mapa.IR_CONTADOR_ALTO] << 16) | regs[mapa.IR_CONTADOR_BAIXO],
        refugo=regs[mapa.IR_REFUGO],
        codigo_falha=regs[mapa.IR_CODIGO_FALHA],
    )

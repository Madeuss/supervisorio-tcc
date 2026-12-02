"""Camada Modbus RTU do simulador: as máquinas como escravos no barramento.

O endereço de cada máquina pode mudar com a linha rodando (painel ou console). Para isso,
o servidor tem um escravo registrado em *cada* endereço válido (1–247); a cada requisição,
ele procura qual máquina está naquele endereço agora:

- nenhuma: silêncio (o mestre leva timeout, como num barramento real);
- duas ou mais (conflito): silêncio também. Num RS485 de verdade as respostas colidem,
  o CRC chega errado e o mestre descarta; o efeito para ele é o mesmo, sem resposta;
- uma: responde com os sinais dela, a não ser que o "cabo" esteja desconectado.
"""

from __future__ import annotations

from functools import partial

from pymodbus.constants import ExcCodes
from pymodbus.simulator import DataType, SimData, SimDevice

import mapa
from simulador.modelo import Linha, Maquina

FC_ENTRADAS_DISCRETAS = 2
FC_REGISTRADORES_ENTRADA = 4
ENDERECO_MIN, ENDERECO_MAX = 1, 247  # faixa de escravos do Modbus RTU


def entradas_discretas(linha: Linha, i: int) -> list[bool]:
    m = linha.maquinas[i]
    bits = [False] * mapa.N_ENTRADAS_DISCRETAS
    bits[mapa.DI_LIGADA] = m.ligada
    bits[mapa.DI_EMERGENCIA] = m.emergencia
    bits[mapa.DI_FALHA] = m.falha
    bits[mapa.DI_EM_CICLO] = m.em_ciclo
    bits[mapa.DI_PECA_ENTRADA] = linha.peca_na_entrada(i)
    bits[mapa.DI_SAIDA_OCUPADA] = linha.saida_ocupada(i)
    return bits


def registradores_entrada(m: Maquina) -> list[int]:
    regs = [0] * mapa.N_REGISTRADORES_ENTRADA
    regs[mapa.IR_CONTADOR_ALTO] = m.contador >> 16
    regs[mapa.IR_CONTADOR_BAIXO] = m.contador & 0xFFFF
    regs[mapa.IR_REFUGO] = m.refugo
    regs[mapa.IR_CODIGO_FALHA] = m.codigo_falha
    return regs


def maquinas_no_endereco(linha: Linha, endereco: int) -> list[int]:
    """Índices das máquinas configuradas neste endereço Modbus (mais de uma = conflito)."""
    return [i for i in linha.indices_simulados if linha.maquinas[i].endereco_modbus == endereco]


def quem_responde(linha: Linha, endereco: int) -> int | None:
    """Índice da máquina que responde neste endereço, ou None se o mestre não terá resposta."""
    indices = maquinas_no_endereco(linha, endereco)
    if len(indices) != 1 or linha.maquinas[indices[0]].sem_comunicacao:
        return None
    return indices[0]


async def atualizar_registradores(linha: Linha, endereco: int, func_code: int, _inicio: int,
                                  _endereco_reg: int, _quantidade: int, registradores: list[int],
                                  valores_escrita) -> ExcCodes | None:
    """Chamado pelo pymodbus a cada requisição: copia o estado da máquina para a memória do escravo."""
    if valores_escrita is not None:
        return ExcCodes.ILLEGAL_FUNCTION  # a máquina é só leitura para o supervisório
    i = quem_responde(linha, endereco)
    if i is None:
        return None  # a resposta será descartada pelo filtro do barramento
    if func_code == FC_ENTRADAS_DISCRETAS:
        registradores[0] = sum(1 << b for b, v in enumerate(entradas_discretas(linha, i)) if v)
    elif func_code == FC_REGISTRADORES_ENTRADA:
        registradores[:mapa.N_REGISTRADORES_ENTRADA] = registradores_entrada(linha.maquinas[i])
    return None


def criar_escravo(linha: Linha, endereco: int) -> SimDevice:
    return SimDevice(
        id=endereco,
        simdata=(
            [SimData(0, values=[False], datatype=DataType.BITS)],  # bobinas: não usadas
            [SimData(0, values=[False] * mapa.N_ENTRADAS_DISCRETAS, datatype=DataType.BITS)],
            [SimData(0, values=0, datatype=DataType.REGISTERS)],  # holding: não usados
            [SimData(0, values=[0] * mapa.N_REGISTRADORES_ENTRADA, datatype=DataType.REGISTERS)],
        ),
        action=partial(atualizar_registradores, linha, endereco),
    )


def criar_escravos(linha: Linha) -> list[SimDevice]:
    """Um escravo por endereço válido, mais o id 0, que no pymodbus atende "qualquer outro"
    (sem ele, um endereço fora da lista gera erro interno). Quem não tem máquina fica mudo."""
    return [criar_escravo(linha, e) for e in range(ENDERECO_MIN, ENDERECO_MAX + 1)] + [criar_escravo(linha, 0)]


def filtro_barramento(linha: Linha, enviando: bool, quadro: bytes) -> bytes:
    """Descarta as respostas que um barramento real não teria (ver docstring do módulo)."""
    if enviando and quadro and quem_responde(linha, quadro[0]) is None:  # 1º byte do quadro = endereço
        return b""
    return quadro

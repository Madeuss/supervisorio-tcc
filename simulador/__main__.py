"""Simulador da linha: 5 escravos Modbus RTU (endereços 1–5) no mesmo barramento.

    python -m simulador                          # RTU sobre TCP local (socket://127.0.0.1:5020)
    python -m simulador --porta COM10            # porta serial (com0com ou adaptador RS485)
    python -m simulador --cenario melhoria --velocidade 10

Comandos no console (para a demo; agem no simulador, nunca passam pelo supervisório):
    f N   falha na máquina N (de novo: repara)      e N   emergência liga/desliga
    d N   desliga/religa a máquina N                c N   derruba/restabelece a comunicação
    s     mostra o estado atual                      q     sai
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import math
import socket
import sys
import time
from functools import partial

from pymodbus import FramerType
from pymodbus.constants import ExcCodes
from pymodbus.server import ModbusSerialServer
from pymodbus.simulator import DataType, SimData, SimDevice

import mapa
from simulador.modelo import CENARIOS, DT, SEM_EVENTOS, Eventos, Linha, Maquina

FC_ENTRADAS_DISCRETAS = 2
FC_REGISTRADORES_ENTRADA = 4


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


async def atualizar_registradores(linha: Linha, i: int, func_code: int, _inicio: int,
                                  _endereco: int, _quantidade: int, registradores: list[int],
                                  valores_escrita) -> ExcCodes | None:
    """Chamado pelo pymodbus a cada requisição: copia o estado do modelo para a memória do escravo."""
    if valores_escrita is not None:
        return ExcCodes.ILLEGAL_FUNCTION  # a máquina é só leitura para o supervisório
    if func_code == FC_ENTRADAS_DISCRETAS:
        registradores[0] = sum(1 << b for b, v in enumerate(entradas_discretas(linha, i)) if v)
    elif func_code == FC_REGISTRADORES_ENTRADA:
        registradores[:mapa.N_REGISTRADORES_ENTRADA] = registradores_entrada(linha.maquinas[i])
    return None


def criar_escravo(linha: Linha, i: int, endereco: int | None = None) -> SimDevice:
    return SimDevice(
        id=linha.maquinas[i].endereco if endereco is None else endereco,
        simdata=(
            [SimData(0, values=[False], datatype=DataType.BITS)],  # bobinas: não usadas
            [SimData(0, values=[False] * mapa.N_ENTRADAS_DISCRETAS, datatype=DataType.BITS)],
            [SimData(0, values=0, datatype=DataType.REGISTERS)],  # holding: não usados
            [SimData(0, values=[0] * mapa.N_REGISTRADORES_ENTRADA, datatype=DataType.REGISTERS)],
        ),
        action=partial(atualizar_registradores, linha, i),
    )


def filtro_sem_comunicacao(linha: Linha, enviando: bool, quadro: bytes) -> bytes:
    """Descarta respostas que um barramento real não teria: o mestre leva timeout, como no cabo.

    - escravo marcado como 'sem comunicação';
    - endereço que não existe na linha (o pymodbus responderia com exceção 04).
    """
    if enviando and quadro:
        endereco = quadro[0]  # 1º byte do quadro RTU = endereço do escravo
        m = next((m for m in linha.maquinas if m.endereco == endereco), None)
        if m is None or m.sem_comunicacao:
            return b""
    return quadro


def porta_tcp_ocupada(porta: str) -> bool:
    """No Windows, dois servidores conseguem escutar a mesma porta TCP e um 'rouba' o tráfego do outro."""
    if not porta.startswith("socket://"):
        return False
    host, _, numero = porta.removeprefix("socket://").rpartition(":")
    try:
        with socket.create_connection((host, int(numero)), timeout=0.5):
            return True
    except OSError:
        return False


def agora(linha: Linha) -> str:
    s = int(linha.tempo)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


def imprimir_log(linha: Linha) -> None:
    for texto in linha.log:
        print(f"[{agora(linha)}] {texto}", flush=True)
    linha.log.clear()


def imprimir_status(linha: Linha) -> None:
    print(f"[{agora(linha)}] cenário {linha.cenario} | peças boas na saída: {linha.saida_linha}")
    print(f"  {'Máquina':<17}{'fase':<12}{'lig':>4}{'emg':>4}{'flh':>4}{'com':>4}"
          f"{'fila':>6}{'peças':>8}{'refugo':>7}")
    for i, m in enumerate(linha.maquinas):
        fila = "-" if i == 0 else str(linha.filas[i])
        print(f"  M{m.endereco} {m.nome:<14}{m.fase.value:<12}{int(m.ligada):>4}{int(m.emergencia):>4}"
              f"{int(m.falha):>4}{int(not m.sem_comunicacao):>4}{fila:>6}{m.contador:>8}{m.refugo:>7}")


def comando(linha: Linha, texto: str) -> bool:
    """Aplica um comando do console. Retorna False para sair."""
    partes = texto.strip().lower().split()
    if not partes:
        return True
    cmd = partes[0]
    if cmd == "q":
        return False
    if cmd == "s":
        imprimir_status(linha)
        return True
    try:
        m = next(m for m in linha.maquinas if m.endereco == int(partes[1]))
    except (IndexError, ValueError, StopIteration):
        print("uso: f|e|d|c N (N = 1 a 5), s, q")
        return True
    if cmd == "f":
        if m.falha:
            m.limpar_falha()
            linha._registrar(m, "falha reparada (manual)")
        else:
            m.iniciar_falha(math.inf, 3)
            linha._registrar(m, "FALHA 3 (manual) — 'f' de novo para reparar")
    elif cmd == "e":
        m.emergencia_t = 0.0 if m.emergencia else math.inf
        linha._registrar(m, "EMERGÊNCIA acionada (manual)" if m.emergencia else "emergência liberada (manual)")
    elif cmd == "d":
        m.desligada_t = 0.0 if not m.ligada else math.inf
        linha._registrar(m, "religada (manual)" if m.ligada else "desligada (manual)")
    elif cmd == "c":
        m.sem_com_t = 0.0 if m.sem_comunicacao else math.inf
        linha._registrar(m, "SEM COMUNICAÇÃO (manual)" if m.sem_comunicacao else "comunicação restabelecida (manual)")
    else:
        print("uso: f|e|d|c N (N = 1 a 5), s, q")
    imprimir_log(linha)
    return True


async def rodar_linha(linha: Linha, velocidade: float, status_s: float) -> None:
    """Avança o modelo em tempo real (vezes `velocidade`), compensando o atraso do timer."""
    ultimo = time.monotonic()
    acumulado = 0.0
    proximo_status = status_s
    while True:
        await asyncio.sleep(0.05)
        t = time.monotonic()
        acumulado += (t - ultimo) * velocidade
        ultimo = t
        while acumulado >= DT:
            linha.passo(DT)
            acumulado -= DT
        imprimir_log(linha)
        if status_s and linha.tempo >= proximo_status:
            imprimir_status(linha)
            proximo_status += status_s


async def ler_console(linha: Linha) -> None:
    loop = asyncio.get_running_loop()
    while True:
        texto = await loop.run_in_executor(None, sys.stdin.readline)
        if not texto or not comando(linha, texto):  # EOF ou "q"
            return


async def principal(a: argparse.Namespace) -> None:
    eventos = SEM_EVENTOS if a.sem_eventos else Eventos()
    linha = Linha(a.cenario, capacidade_fila=a.fila, eventos=eventos, seed=a.seed)
    escravos = [criar_escravo(linha, i) for i in range(len(linha.maquinas))]
    # id 0 = "qualquer outro endereço" no pymodbus; sem ele, um endereço inexistente gera erro
    # interno. A resposta dele é descartada pelo filtro, então o mestre só vê timeout.
    escravos.append(criar_escravo(linha, 0, endereco=0))
    servidor = ModbusSerialServer(
        escravos,
        framer=FramerType.RTU,
        port=a.porta,
        baudrate=a.baud,
        parity=mapa.PARIDADE,
        bytesize=mapa.BITS_DADOS,
        stopbits=mapa.BITS_PARADA,
        trace_packet=partial(filtro_sem_comunicacao, linha),
    )
    print(f"Simulador: 5 escravos RTU (end. {mapa.ENDERECOS[0]}–{mapa.ENDERECOS[-1]}) em {a.porta}, "
          f"{a.baud} 8{mapa.PARIDADE}{mapa.BITS_PARADA}, cenário '{a.cenario}', velocidade {a.velocidade:g}x")
    print("Comandos: f|e|d|c N (falha, emergência, desliga, comunicação), s (status), q (sair)\n", flush=True)

    tarefas = [asyncio.create_task(servidor.serve_forever()),
               asyncio.create_task(rodar_linha(linha, a.velocidade, a.status))]
    if not a.sem_console:
        tarefas.append(asyncio.create_task(ler_console(linha)))
    try:
        await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        await servidor.shutdown()
        for t in tarefas:
            t.cancel()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Simulador Modbus RTU das 5 máquinas da linha.")
    ap.add_argument("--porta", default=mapa.PORTA_PADRAO, help="COMx, /dev/tty... ou socket://host:porta")
    ap.add_argument("--baud", type=int, default=mapa.BAUDRATE)
    ap.add_argument("--cenario", choices=CENARIOS, default="base")
    ap.add_argument("--velocidade", type=float, default=1.0, help="fator de tempo (10 = 10x mais rápido)")
    ap.add_argument("--fila", type=int, default=5, help="capacidade da fila entre máquinas")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--sem-eventos", action="store_true", help="sem emergência/pausa/queda de comunicação aleatórias")
    ap.add_argument("--status", type=float, default=60, help="imprime o status a cada N s simulados (0 = nunca)")
    ap.add_argument("--sem-console", action="store_true", help="não lê comandos do teclado")
    ap.add_argument("-v", "--verbose", action="store_true", help="log do pymodbus")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.WARNING)
    if porta_tcp_ocupada(a.porta):
        sys.exit(f"Já existe algo escutando em {a.porta} (outro simulador aberto?). Feche-o antes.")
    try:
        asyncio.run(principal(a))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

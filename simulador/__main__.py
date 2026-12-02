"""Simulador da linha: 5 máquinas como escravos Modbus RTU no mesmo barramento,
mais o Painel das Máquinas (web) com os botões de cada uma.

    python -m simulador                          # RTU sobre TCP local (socket://127.0.0.1:5020)
    python -m simulador --porta COM10            # porta serial (com0com ou adaptador RS485)
    python -m simulador --cenario melhoria --velocidade 10

Painel das Máquinas: http://localhost:8001 (--porta-painel, --sem-painel). Sem --pin, só abre neste
computador; com --pin 4821, abre na rede (tablet) e os comandos pedem o PIN.

Comandos no console (os mesmos do painel; agem nas máquinas, nunca pelo supervisório):
    f N   falha na máquina N (de novo: repara)      e N   emergência aciona/rearma
    d N   desliga/religa a máquina N                c N   desconecta/reconecta o cabo
    a N E muda o endereço Modbus da máquina N para E
    m X   troca o cenário (base, melhoria)          s     mostra o estado    q  sai
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import sqlite3
import sys
import time
from functools import partial

import uvicorn
from pymodbus import FramerType
from pymodbus.server import ModbusSerialServer

import mapa
from coletor.banco import Banco
from simulador import controle
from simulador.escravos import criar_escravos, filtro_barramento, quem_responde
from simulador.modelo import CENARIOS, DT, SEM_EVENTOS, Eventos, Linha
from simulador.painel import criar_painel, pin_valido

USO = "uso: f|e|d|c N, a N ENDERECO, m CENARIO, s, q   (N = número da máquina, 1 a 5)"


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


def ip_na_rede() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))  # não envia nada; só escolhe a interface de saída
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def agora(linha: Linha) -> str:
    s = int(linha.tempo)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


def imprimir_log(linha: Linha) -> None:
    for texto in linha.log:
        print(f"[{agora(linha)}] {texto}", flush=True)
    linha.log.clear()


def imprimir_status(linha: Linha) -> None:
    print(f"[{agora(linha)}] cenário {linha.cenario} | peças boas na saída: {linha.saida_linha}")
    print(f"  {'Máquina':<17}{'end':>4}{'fase':>12}{'lig':>5}{'emg':>4}{'flh':>4}{'com':>4}"
          f"{'fila':>6}{'peças':>8}{'refugo':>7}")
    for i in linha.indices_simulados:
        m = linha.maquinas[i]
        fila = "-" if i == 0 else str(linha.filas[i])
        responde = quem_responde(linha, m.endereco_modbus) == i
        print(f"  M{m.endereco} {m.nome:<14}{m.endereco_modbus:>4}{m.fase.value:>12}{int(m.ligada):>5}"
              f"{int(m.emergencia):>4}{int(m.falha):>4}{int(responde):>4}{fila:>6}{m.contador:>8}{m.refugo:>7}")


def comando(linha: Linha, texto: str) -> bool:
    """Aplica um comando do console. Retorna False para sair."""
    partes = texto.strip().lower().split()
    if not partes:
        return True
    cmd, args = partes[0], partes[1:]
    try:
        if cmd == "q":
            return False
        if cmd == "s":
            imprimir_status(linha)
        elif cmd == "m" and args:
            controle.cenario(linha, args[0])
        elif cmd in "fedca" and args:
            m = controle.maquina(linha, int(args[0]))
            if cmd == "f":
                controle.reparar(linha, m) if m.falha else controle.falha(linha, m, 3)
            elif cmd == "e":
                controle.emergencia(linha, m, not m.emergencia)
            elif cmd == "d":
                controle.ligar(linha, m, not m.ligada)
            elif cmd == "c":
                controle.cabo(linha, m, m.sem_comunicacao)
            elif cmd == "a" and len(args) == 2:
                controle.endereco(linha, m, int(args[1]))
            else:
                print(USO)
        else:
            print(USO)
    except controle.ErroComando as erro:
        print(erro)
    except ValueError:
        print(USO)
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


def ler_pecas_m1(caminho: str, inicio: float, ultimo_id: int) -> tuple[int, int]:
    banco = Banco(caminho, somente_leitura=True)
    try:
        return banco.novas_pecas_boas(1, inicio, ultimo_id)
    finally:
        banco.fechar()


async def alimentar_m2(linha: Linha, caminho: str, inicio: float) -> None:
    ultimo_id = 0
    while True:
        try:
            ultimo_id, pecas = await asyncio.to_thread(ler_pecas_m1, caminho, inicio, ultimo_id)
            linha.pecas_pendentes_m1 += pecas
        except FileNotFoundError:  # o coletor ainda vai criar o banco
            pass
        except sqlite3.OperationalError as erro:
            logging.debug("Aguardando leitura da produção da M1: %s", erro)
        await asyncio.sleep(0.25)


async def ler_console(linha: Linha) -> None:
    loop = asyncio.get_running_loop()
    while True:
        texto = await loop.run_in_executor(None, sys.stdin.readline)
        if not texto or not comando(linha, texto):  # EOF ou "q"
            return


def porta_livre(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", porta))
            return True
        except OSError:
            return False


async def principal(a: argparse.Namespace) -> None:
    inicio = time.time()
    eventos = SEM_EVENTOS if a.sem_eventos else Eventos()
    linha = Linha(a.cenario, capacidade_fila=a.fila, eventos=eventos, seed=a.seed,
                  m1_externa=bool(a.banco_m1))
    servidor = ModbusSerialServer(
        criar_escravos(linha),
        framer=FramerType.RTU,
        port=a.porta,
        baudrate=a.baud,
        parity=mapa.PARIDADE,
        bytesize=mapa.BITS_DADOS,
        stopbits=mapa.BITS_PARADA,
        trace_packet=partial(filtro_barramento, linha),
    )
    primeiro = linha.maquinas[linha.indices_simulados.start].endereco
    print(f"Simulador: M{primeiro}–M{mapa.ENDERECOS[-1]} em {a.porta}, "
          f"{a.baud} 8{mapa.PARIDADE}{mapa.BITS_PARADA}, cenário '{a.cenario}', velocidade {a.velocidade:g}x")

    tarefas = [asyncio.create_task(servidor.serve_forever()),
               asyncio.create_task(rodar_linha(linha, a.velocidade, a.status))]
    if a.banco_m1:
        tarefas.append(asyncio.create_task(alimentar_m2(linha, a.banco_m1, inicio)))
        print(f"M1 externa: fila da M2 alimentada pela produção registrada em {a.banco_m1}")
    painel = None
    if not a.sem_painel:
        if porta_livre(a.porta_painel):
            info = {"porta_modbus": a.porta, "velocidade": a.velocidade, "porta_supervisorio": a.porta_supervisorio}
            # Sem PIN, só este computador abre o painel; com PIN, a rede abre (tablet) e os comandos pedem o PIN.
            host = "0.0.0.0" if a.pin else "127.0.0.1"
            painel = uvicorn.Server(uvicorn.Config(criar_painel(linha, info, pin=a.pin), host=host,
                                                   port=a.porta_painel, log_level="warning"))
            tarefas.append(asyncio.create_task(painel.serve()))
            if a.pin:
                print(f"Painel das Máquinas: http://localhost:{a.porta_painel}  "
                      f"(tablet: http://{ip_na_rede()}:{a.porta_painel}, comandos pedem o PIN)")
            else:
                print(f"Painel das Máquinas: http://localhost:{a.porta_painel}  "
                      "(só neste computador; para abrir no tablet, inicie com --pin)")
        else:
            print(f"AVISO: porta {a.porta_painel} ocupada; seguindo sem o Painel das Máquinas.")
    if not a.sem_console:
        print("Comandos: f|e|d|c N (falha, emergência, desliga, cabo), a N END, m CENARIO, s, q")
        tarefas.append(asyncio.create_task(ler_console(linha)))
    print(flush=True)
    try:
        await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        if painel:
            painel.should_exit = True
        await servidor.shutdown()
        for t in tarefas:
            t.cancel()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Simulador Modbus RTU das 5 máquinas, com o Painel das Máquinas.")
    ap.add_argument("--porta", default=mapa.PORTA_PADRAO, help="COMx, /dev/tty... ou socket://host:porta")
    ap.add_argument("--banco-m1", help="simula M2 a M5 e lê a produção da M1 externa deste banco")
    ap.add_argument("--baud", type=int, default=mapa.BAUDRATE)
    ap.add_argument("--cenario", choices=CENARIOS, default="base")
    ap.add_argument("--velocidade", type=float, default=1.0, help="fator de tempo (10 = 10x mais rápido)")
    ap.add_argument("--fila", type=int, default=5, help="capacidade da fila entre máquinas")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--sem-eventos", action="store_true", help="sem emergência/pausa/queda de comunicação aleatórias")
    ap.add_argument("--status", type=float, default=60, help="imprime o status a cada N s simulados (0 = nunca)")
    ap.add_argument("--sem-console", action="store_true", help="não lê comandos do teclado")
    ap.add_argument("--porta-painel", type=int, default=8001, help="porta HTTP do Painel das Máquinas")
    ap.add_argument("--sem-painel", action="store_true", help="não abre o Painel das Máquinas")
    ap.add_argument("--porta-supervisorio", type=int, default=8000, help="só para o link no painel")
    ap.add_argument("--pin", help="abre o painel para a rede (tablet), com este PIN de 4 a 8 dígitos; "
                                  "sem ele, o painel só abre neste computador")
    ap.add_argument("-v", "--verbose", action="store_true", help="log do pymodbus")
    a = ap.parse_args()
    if a.pin is not None and not pin_valido(a.pin):
        sys.exit("--pin deve ter de 4 a 8 dígitos (só números).")
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.WARNING)
    if porta_tcp_ocupada(a.porta):
        sys.exit(f"Já existe algo escutando em {a.porta} (outro simulador aberto?). Feche-o antes.")
    try:
        asyncio.run(principal(a))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

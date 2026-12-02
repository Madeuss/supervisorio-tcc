"""Coletor: mestre Modbus RTU que lê as 5 máquinas a cada 1 s e grava o histórico no SQLite.

    python -m coletor                      # socket://127.0.0.1:5020 (simulador local)
    python -m coletor --porta COM11        # porta serial (com0com ou adaptador RS485)

Imprime as mudanças de estado na hora e, a cada `--resumo` s, os indicadores da janela
recente com o gargalo. Somente leitura (ver coletor/modbus.py).
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

import mapa
from coletor.banco import Banco
from coletor.coleta import Coletor, Transicao
from coletor.estados import Estado
from coletor.gargalo import Gargalo, Indicadores, calcular_indicadores, detectar_gargalo
from coletor.modbus import LeitorModbus

COLUNAS = (Estado.PRODUZINDO, Estado.FALHA, Estado.BLOQUEADA, Estado.AGUARDANDO,
           Estado.EMERGENCIA, Estado.DESLIGADA)


def hora(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


def formatar_transicao(t: Transicao, ts: float) -> str:
    para = t.para.value
    if t.codigo_falha:
        para += f" ({t.codigo_falha}: {mapa.CODIGOS_FALHA.get(t.codigo_falha, '?')})"
    de = t.de.value if t.de else "início"
    return f"[{hora(ts)}] M{t.maquina} {mapa.NOMES.get(t.maquina, '?')}: {de} -> {para}"


def formatar_resumo(ind: list[Indicadores], g: Gargalo, prod: dict[int, tuple[int, int]],
                    janela_s: float, ts: float) -> str:
    linhas = [f"[{hora(ts)}] resumo dos últimos {janela_s / 60:g} min"]
    linhas.append(f"  {'Máquina':<17}" + "".join(f"{e.value[:10]:>11}" for e in COLUNAS)
                  + f"{'ativo':>8}{'sem com':>9}{'peças':>7}{'refugo':>7}")
    for i in ind:
        total = i.observado + i.segundos.get(Estado.SEM_COMUNICACAO, 0)
        sem_com = 100 * i.segundos.get(Estado.SEM_COMUNICACAO, 0) / total if total else 0
        pecas, refugo = prod.get(i.endereco, (0, 0))
        marca = " <" if i.endereco == g.endereco else "  "
        linhas.append(f"{marca}M{i.endereco} {i.nome:<14}" + "".join(f"{i.pct(e):>10.1f}%" for e in COLUNAS)
                      + f"{i.ativo_pct:>7.1f}%{sem_com:>8.1f}%{pecas:>7}{refugo:>7}")
    if g.endereco is None:
        linhas.append("  GARGALO: sem dados suficientes no período")
    else:
        situacao = "confirmado" if g.confirmado else "NÃO confirmado pelo padrão"
        margem = f", 2º: M{g.segundo[0]} com {g.segundo[1]:.1f}%" if g.segundo else ""
        linhas.append(f"  GARGALO: M{g.endereco} {mapa.NOMES.get(g.endereco, '?')} "
                      f"({g.ativo_pct:.1f}% ativo{margem}), {situacao}")
        linhas.extend(f"    {ev.texto()}" for ev in g.evidencias)
    return "\n".join(linhas)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Coletor Modbus (somente leitura) das máquinas.")
    ap.add_argument("--porta", default=mapa.PORTA_PADRAO)
    ap.add_argument("--porta-m1", help="porta alternativa para a M1")
    ap.add_argument("--maquinas", type=int, nargs="+", choices=mapa.ENDERECOS,
                    default=mapa.ENDERECOS, help="endereços a consultar (padrão: 1 a 5)")
    ap.add_argument("--baud", type=int, default=mapa.BAUDRATE)
    ap.add_argument("--banco", default="dados/supervisorio.db", help="arquivo SQLite")
    ap.add_argument("--periodo", type=float, default=1.0, help="intervalo entre varreduras (s)")
    ap.add_argument("--timeout", type=float, default=0.15, help="timeout por requisição (s)")
    ap.add_argument("--falhas-sem-com", type=int, default=3,
                    help="leituras seguidas sem resposta até marcar 'sem comunicação'")
    ap.add_argument("--resumo", type=float, default=60, help="imprime o resumo a cada N s (0 = nunca)")
    ap.add_argument("--janela", type=float, default=15, help="janela do resumo/gargalo, em minutos")
    ap.add_argument("--varreduras", type=int, default=0, help="para após N varreduras (0 = sem fim)")
    ap.add_argument("-v", "--verbose", action="store_true", help="log do pymodbus")
    a = ap.parse_args()
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    logging.getLogger("pymodbus").setLevel(logging.DEBUG if a.verbose else logging.CRITICAL)

    enderecos = tuple(dict.fromkeys(a.maquinas))
    if a.porta_m1 and (1 not in enderecos or a.porta_m1 == a.porta):
        ap.error("--porta-m1 exige a inclusão da M1 e uma porta diferente de --porta")

    banco = Banco(a.banco)
    banco.registrar_maquinas(mapa.NOMES)
    leitor = LeitorModbus(a.porta, a.baud, a.timeout)
    leitor_m1 = LeitorModbus(a.porta_m1, a.baud, a.timeout) if a.porta_m1 else None
    coletor = Coletor(leitor, banco, enderecos=enderecos, falhas_para_sem_com=a.falhas_sem_com,
                      lacuna_max=max(5.0, 5 * a.periodo),
                      leitores_por_endereco={1: leitor_m1} if leitor_m1 else None)
    print(f"Coletor: endereços {', '.join(map(str, enderecos))}, a cada {a.periodo:g} s -> {a.banco}",
          flush=True)
    print(f"Porta principal: {a.porta}", flush=True)
    if leitor_m1:
        print(f"Porta da M1: {a.porta_m1}", flush=True)

    n = 0
    proxima = time.monotonic()
    proximo_resumo = time.monotonic() + a.resumo
    try:
        while not a.varreduras or n < a.varreduras:
            ts = time.time()
            for t in coletor.varrer(ts):
                print(formatar_transicao(t, ts), flush=True)
            n += 1
            if a.resumo and time.monotonic() >= proximo_resumo:
                proximo_resumo += a.resumo
                t0 = ts - a.janela * 60
                ind = calcular_indicadores(banco.tempos_por_estado(t0, ts), banco.nomes())
                print(formatar_resumo(ind, detectar_gargalo(ind), banco.producao(t0, ts), a.janela * 60, ts)
                      + "\n", flush=True)
            proxima += a.periodo
            atraso = proxima - time.monotonic()
            if atraso < 0:  # varredura estourou o período: não tenta "recuperar" as perdidas
                proxima = time.monotonic()
            time.sleep(max(0.0, atraso))
    except KeyboardInterrupt:
        pass
    finally:
        if leitor_m1:
            leitor_m1.fechar()
        leitor.fechar()
        banco.fechar()


if __name__ == "__main__":
    main()

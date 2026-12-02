"""Comandos das máquinas: o que um operador faz no painel físico de cada uma.

Usado pelo console do simulador e pelo Painel das Máquinas (web). Agem no "chão de
fábrica" simulado; o supervisório não tem acesso a nada disto (ele só lê via Modbus).
Os comandos são idempotentes: dizem o estado desejado ("emergência acionada"), não "inverta".
"""

from __future__ import annotations

import math

import mapa
from simulador.escravos import ENDERECO_MAX, ENDERECO_MIN, entradas_discretas, maquinas_no_endereco
from simulador.modelo import CENARIOS, Fase, Linha, Maquina


class ErroComando(ValueError):
    """Comando inválido; a mensagem é mostrada ao operador."""


def maquina(linha: Linha, numero: int) -> Maquina:
    for i in linha.indices_simulados:
        m = linha.maquinas[i]
        if m.endereco == numero:
            return m
    raise ErroComando(f"Não existe a máquina M{numero}.")


def ligar(linha: Linha, m: Maquina, ligada: bool) -> None:
    if ligada == m.ligada:
        return
    m.desligada_t = 0.0 if ligada else math.inf
    linha.registrar(m, "ligada pelo painel" if ligada else "desligada pelo painel")


def emergencia(linha: Linha, m: Maquina, acionada: bool) -> None:
    if acionada == m.emergencia:
        return
    m.emergencia_t = math.inf if acionada else 0.0
    linha.registrar(m, "EMERGÊNCIA acionada" if acionada else "emergência rearmada")


def falha(linha: Linha, m: Maquina, codigo: int) -> None:
    if codigo not in mapa.CODIGOS_FALHA or codigo == 0:
        raise ErroComando(f"Código de falha {codigo} não existe.")
    m.iniciar_falha(math.inf, codigo)
    linha.registrar(m, f"FALHA {codigo} ({mapa.CODIGOS_FALHA[codigo]}) provocada")


def reparar(linha: Linha, m: Maquina) -> None:
    if m.falha:
        m.limpar_falha()
        linha.registrar(m, "falha reparada")


def cabo(linha: Linha, m: Maquina, conectado: bool) -> None:
    if conectado == (not m.sem_comunicacao):
        return
    m.sem_com_t = 0.0 if conectado else math.inf
    linha.registrar(m, "cabo RS485 reconectado" if conectado else "cabo RS485 DESCONECTADO")


def endereco(linha: Linha, m: Maquina, novo: int) -> None:
    if not ENDERECO_MIN <= novo <= ENDERECO_MAX:
        raise ErroComando(f"O endereço Modbus vai de {ENDERECO_MIN} a {ENDERECO_MAX}.")
    if novo == m.endereco_modbus:
        return
    antigo, m.endereco_modbus = m.endereco_modbus, novo
    outras = [linha.maquinas[i] for i in maquinas_no_endereco(linha, novo) if linha.maquinas[i] is not m]
    aviso = f": CONFLITO com {', '.join(f'M{o.endereco}' for o in outras)}" if outras else ""
    linha.registrar(m, f"endereço Modbus {antigo} -> {novo}{aviso}")


def cenario(linha: Linha, nome: str) -> None:
    if nome not in CENARIOS:
        raise ErroComando(f"Cenário '{nome}' não existe.")
    if nome != linha.cenario:
        linha.trocar_cenario(nome)
        linha.recentes.append((linha.tempo, f"Cenário trocado para '{nome}'"))
        linha.log.append(f"Cenário trocado para '{nome}'")


def estado(linha: Linha) -> dict:
    """Retrato da linha para o painel."""
    maquinas = []
    for i in linha.indices_simulados:
        m = linha.maquinas[i]
        outras = [linha.maquinas[k].endereco for k in maquinas_no_endereco(linha, m.endereco_modbus) if k != i]
        maquinas.append({
            "numero": m.endereco,
            "nome": m.nome,
            "endereco_modbus": m.endereco_modbus,
            "endereco_supervisorio": m.endereco,  # onde o supervisório procura esta máquina
            "conflito_com": outras,
            "ligada": m.ligada,
            "emergencia": m.emergencia,
            "falha": m.falha,
            "codigo_falha": m.codigo_falha,
            "cabo_conectado": not m.sem_comunicacao,
            "em_ciclo": m.em_ciclo,
            "bloqueada": m.fase is Fase.BLOQUEADA,
            "entradas": entradas_discretas(linha, i),
            "fila_entrada": None if i == 0 else linha.filas[i],
            "contador": m.contador,
            "refugo": m.refugo,
        })
    return {
        "tempo": linha.tempo,
        "cenario": linha.cenario,
        "cenarios": list(CENARIOS),
        "capacidade_fila": linha.capacidade_fila,
        "m1_externa": linha.m1_externa,
        "pecas_pendentes_m1": linha.pecas_pendentes_m1,
        "saida_linha": linha.saida_linha,
        "codigos_falha": {str(k): v for k, v in mapa.CODIGOS_FALHA.items() if k},
        "endereco_faixa": [ENDERECO_MIN, ENDERECO_MAX],
        "maquinas": maquinas,
        "eventos": [{"tempo": t, "texto": txt} for t, txt in reversed(linha.recentes)],
    }

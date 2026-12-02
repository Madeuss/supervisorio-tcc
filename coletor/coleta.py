"""Núcleo do coletor: uma varredura lê as máquinas, deriva o estado e grava no banco.

Independe do relógio e do barramento (recebe `ts` e um leitor), para poder ser testado
com o modelo da linha no lugar do Modbus.
"""

from __future__ import annotations

from dataclasses import dataclass

import mapa
from coletor.banco import Banco
from coletor.estados import Estado, derivar_estado
from coletor.modbus import Leitura, ler_maquina


@dataclass
class Transicao:
    maquina: int
    de: Estado | None
    para: Estado
    codigo_falha: int | None


def incremento(anterior: int, atual: int, bits: int) -> int:
    """Peças novas entre duas leituras de um contador de `bits` bits.

    Se o valor caiu: perto do topo é estouro (volta pelo zero); senão o CLP/simulador foi
    reiniciado e o contador recomeçou do zero.
    """
    if atual >= anterior:
        return atual - anterior
    modulo = 1 << bits
    if anterior > modulo // 2 and atual < modulo // 2:
        return atual + modulo - anterior
    return atual


@dataclass
class _Maquina:
    estado: Estado | None = None
    codigo_falha: int | None = None
    falhas_seguidas: int = 0
    contador: int | None = None
    refugo: int | None = None


class Coletor:
    def __init__(self, leitor, banco: Banco, enderecos=mapa.ENDERECOS,
                 falhas_para_sem_com: int = 3, lacuna_max: float = 5.0, *,
                 leitores_por_endereco=None):
        """
        falhas_para_sem_com: leituras seguidas sem resposta até declarar "sem comunicação".
            Uma resposta perdida num RS485 é normal (ruído); três seguidas é cabo/escravo fora.
        lacuna_max: acima disso (s) entre varreduras, não emenda o intervalo de estado.
        leitores_por_endereco: portas alternativas para endereços fora do barramento principal.
        """
        self.banco = banco
        self.enderecos = tuple(enderecos)
        alternativas = leitores_por_endereco or {}
        self._leitores_por_endereco = {e: alternativas.get(e, leitor) for e in self.enderecos}
        self.falhas_para_sem_com = falhas_para_sem_com
        self.lacuna_max = lacuna_max
        self._m = {e: _Maquina() for e in self.enderecos}

    def varrer(self, ts: float) -> list[Transicao]:
        transicoes = []
        for leitor in dict.fromkeys(self._leitores_por_endereco.values()):
            leitor.iniciar_varredura()
        for e, leitor in self._leitores_por_endereco.items():
            t = self._processar(ler_maquina(leitor, e), ts)
            if t:
                transicoes.append(t)
        self.banco.commit()
        return transicoes

    def _processar(self, lt: Leitura, ts: float) -> Transicao | None:
        m = self._m[lt.escravo]
        if lt.ok:
            m.falhas_seguidas = 0
            estado = derivar_estado(lt.entradas)
            codigo = lt.codigo_falha if estado is Estado.FALHA else None
            self._contar_producao(m, lt, ts)
        else:
            m.falhas_seguidas += 1
            if m.falhas_seguidas < self.falhas_para_sem_com:
                if m.estado is None:
                    return None  # nunca respondeu ainda: espera completar as tentativas
                estado, codigo = m.estado, m.codigo_falha  # mantém o último estado conhecido
            else:
                estado, codigo = Estado.SEM_COMUNICACAO, None

        self.banco.registrar_estado(lt.escravo, estado, codigo, ts, self.lacuna_max)
        if lt.ok or estado is Estado.SEM_COMUNICACAO:  # na falha tolerada, a tela fica com a última leitura boa
            self.banco.atualizar_leitura_atual(lt.escravo, ts, estado, lt.entradas,
                                               lt.contador, lt.refugo, lt.codigo_falha)
        transicao = None
        if (estado, codigo) != (m.estado, m.codigo_falha):
            transicao = Transicao(lt.escravo, m.estado, estado, codigo)
        m.estado, m.codigo_falha = estado, codigo
        return transicao

    def _contar_producao(self, m: _Maquina, lt: Leitura, ts: float) -> None:
        if m.contador is not None:
            pecas = incremento(m.contador, lt.contador, 32)
            refugo = incremento(m.refugo, lt.refugo, 16)
            self.banco.registrar_producao(lt.escravo, ts, pecas, refugo)
        # 1ª leitura (ou após reinício do coletor) só define a referência
        m.contador, m.refugo = lt.contador, lt.refugo

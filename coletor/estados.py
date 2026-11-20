"""Derivação do estado de cada máquina a partir dos sinais lidos via Modbus."""

from __future__ import annotations

from enum import Enum

import mapa


class Estado(Enum):
    SEM_COMUNICACAO = "Sem comunicação"
    EMERGENCIA = "Emergência"
    FALHA = "Falha"
    DESLIGADA = "Desligada"
    PRODUZINDO = "Produzindo"
    BLOQUEADA = "Bloqueada"
    AGUARDANDO = "Aguardando peça"
    # Ligada, saudável, com peça e sem produzir: o CLP não sabe o porquê (limite conhecido).
    PARADA_NAO_JUSTIFICADA = "Parada não justificada"


class Categoria(Enum):
    """Grupo de cor na tela (convenção da empresa: funcionando verde, parada vermelha, alerta amarelo)."""

    FUNCIONANDO = "funcionando"
    PARADA = "parada"
    ALERTA = "alerta"  # máquina saudável, problema no fluxo
    DESCONHECIDO = "desconhecido"  # sem dado


CATEGORIA = {
    Estado.PRODUZINDO: Categoria.FUNCIONANDO,
    Estado.FALHA: Categoria.PARADA,
    Estado.EMERGENCIA: Categoria.PARADA,
    Estado.DESLIGADA: Categoria.PARADA,
    Estado.PARADA_NAO_JUSTIFICADA: Categoria.PARADA,
    Estado.BLOQUEADA: Categoria.ALERTA,
    Estado.AGUARDANDO: Categoria.ALERTA,
    Estado.SEM_COMUNICACAO: Categoria.DESCONHECIDO,
}


def derivar_estado(entradas: list[bool] | None) -> Estado:
    """Aplica a ordem de prioridade do projeto. `None` = a leitura deu timeout/erro."""
    if entradas is None:
        return Estado.SEM_COMUNICACAO
    if entradas[mapa.DI_EMERGENCIA]:
        return Estado.EMERGENCIA
    if entradas[mapa.DI_FALHA]:
        return Estado.FALHA
    if not entradas[mapa.DI_LIGADA]:
        return Estado.DESLIGADA
    if entradas[mapa.DI_EM_CICLO]:
        return Estado.PRODUZINDO
    if entradas[mapa.DI_SAIDA_OCUPADA]:
        return Estado.BLOQUEADA
    if not entradas[mapa.DI_PECA_ENTRADA]:
        return Estado.AGUARDANDO
    return Estado.PARADA_NAO_JUSTIFICADA

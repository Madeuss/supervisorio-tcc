"""Modelo da linha de 5 máquinas em sequência, com fila (buffer) entre elas.

Python puro, sem Modbus: dá para rodar e validar sozinho
(`python -m simulador.modelo --horas 8 --cenario melhoria`).

Cada máquina expõe só o que um CLP de verdade enxergaria (os sinais do mapa de
registradores). O *estado* (produzindo, bloqueada...) é derivado no coletor.
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field
from enum import Enum

from mapa import CODIGOS_FALHA, ENDERECOS, NOMES

DT = 0.1  # passo da simulação, em segundos simulados


@dataclass(frozen=True)
class Parametros:
    """Parâmetros de uma máquina."""

    ciclo_s: float  # tempo médio de ciclo
    ciclo_dp: float  # desvio padrão do ciclo
    mtbf_min: float  # tempo médio entre falhas, contado só em produção
    reparo_s: tuple[float, float]  # duração da falha (mín, máx)
    p_refugo: float = 0.0  # probabilidade de uma peça sair como refugo


# Cenário "melhoria": o Processamento foi acelerado e o gargalo migra para a Inspeção.
CENARIOS: dict[str, dict[int, Parametros]] = {
    "base": {
        1: Parametros(4.0, 0.4, 60, (20, 60)),
        2: Parametros(9.0, 1.0, 20, (30, 90), p_refugo=0.01),
        3: Parametros(5.5, 0.6, 40, (20, 60), p_refugo=0.005),
        4: Parametros(6.5, 0.6, 45, (20, 60), p_refugo=0.04),
        5: Parametros(3.5, 0.4, 90, (15, 45)),
    },
}
CENARIOS["melhoria"] = {**CENARIOS["base"], 2: Parametros(5.0, 0.5, 40, (20, 60), p_refugo=0.01)}


@dataclass(frozen=True)
class Eventos:
    """Taxas (por máquina, por hora) e durações (s) dos eventos aleatórios."""

    emergencia_h: float = 0.3
    emergencia_s: tuple[float, float] = (15, 40)
    pausa_h: float = 0.2  # operador desliga a máquina
    pausa_s: tuple[float, float] = (60, 180)
    sem_com_h: float = 0.3  # escravo para de responder
    sem_com_s: tuple[float, float] = (5, 20)


SEM_EVENTOS = Eventos(emergencia_h=0, pausa_h=0, sem_com_h=0)


class Fase(Enum):
    """Fase do processo da máquina (independe de falha/emergência, que só a congelam)."""

    AGUARDANDO = "aguardando"  # sem peça
    PRODUZINDO = "produzindo"  # peça em processo
    BLOQUEADA = "bloqueada"  # peça pronta, sem espaço na saída


@dataclass
class Maquina:
    endereco: int  # número da máquina na linha (M1..M5); também o endereço Modbus de fábrica
    nome: str
    p: Parametros
    endereco_modbus: int = 0  # endereço em que responde no barramento (pode ser trocado no painel)
    fase: Fase = Fase.AGUARDANDO
    restante_ciclo: float = 0.0
    peca_refugo: bool = False  # a peça em processo vai sair como refugo?
    # Condições sobrepostas, em segundos restantes (math.inf = manual, até desfazer).
    falha_t: float = 0.0
    emergencia_t: float = 0.0
    desligada_t: float = 0.0
    sem_com_t: float = 0.0
    codigo_falha: int = 0
    contador: int = 0  # peças concluídas (inclui refugo), 32 bits
    refugo: int = 0  # 16 bits

    @property
    def ligada(self) -> bool:
        return self.desligada_t <= 0

    @property
    def emergencia(self) -> bool:
        return self.emergencia_t > 0

    @property
    def falha(self) -> bool:
        return self.falha_t > 0

    @property
    def sem_comunicacao(self) -> bool:
        return self.sem_com_t > 0

    @property
    def operando(self) -> bool:
        """Pode avançar o processo agora?"""
        return self.ligada and not self.emergencia and not self.falha

    @property
    def em_ciclo(self) -> bool:
        return self.operando and self.fase is Fase.PRODUZINDO

    def iniciar_falha(self, duracao: float, codigo: int) -> None:
        self.falha_t, self.codigo_falha = duracao, codigo

    def limpar_falha(self) -> None:
        self.falha_t, self.codigo_falha = 0.0, 0


@dataclass
class Linha:
    cenario: str = "base"
    capacidade_fila: int = 5
    eventos: Eventos = field(default_factory=Eventos)
    seed: int | None = None
    tempo: float = 0.0  # segundos simulados
    log: list[str] = field(default_factory=list)  # eventos para o console (consumido por fora)
    recentes: deque = field(default_factory=lambda: deque(maxlen=40))  # (tempo, texto) para o painel
    m1_externa: bool = False

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        params = CENARIOS[self.cenario]
        self.maquinas = [Maquina(e, NOMES[e], params[e], endereco_modbus=e) for e in ENDERECOS]
        self.indices_simulados = range(int(self.m1_externa), len(self.maquinas))
        # filas[i] = peças esperando na entrada da máquina i (a primeira tem matéria-prima infinita)
        self.filas = [0] * len(self.maquinas)
        self.pecas_pendentes_m1 = 0  # lote externo à espera de espaço na fila da M2
        self.saida_linha = 0  # peças boas que saíram da última máquina

    # --- sinais que o CLP de cada máquina enxerga ------------------------------------

    def peca_na_entrada(self, i: int) -> bool:
        return i == 0 or self.filas[i] > 0

    def saida_ocupada(self, i: int) -> bool:
        return self.maquinas[i].fase is Fase.BLOQUEADA

    # --- passo da simulação ---------------------------------------------------------

    def passo(self, dt: float = DT) -> None:
        for i in self.indices_simulados:
            self._eventos(self.maquinas[i], dt)
        for i in reversed(self.indices_simulados):  # de trás para frente: libera espaço antes
            self._produzir_e_entregar(i, dt)
        if self.pecas_pendentes_m1:
            transferidas = min(self.pecas_pendentes_m1, self.capacidade_fila - self.filas[1])
            self.filas[1] += transferidas
            self.pecas_pendentes_m1 -= transferidas
        for i in self.indices_simulados:
            self._iniciar_ciclo(i)
        self.tempo += dt

    def _sorteio(self, taxa_por_hora: float, dt: float) -> bool:
        return taxa_por_hora > 0 and self.rng.random() < taxa_por_hora * dt / 3600

    def registrar(self, m: Maquina, texto: str) -> None:
        linha = f"M{m.endereco} {m.nome}: {texto}"
        self.log.append(linha)
        self.recentes.append((self.tempo, linha))

    def trocar_cenario(self, cenario: str) -> None:
        """Troca os parâmetros das máquinas sem parar a linha (o ciclo em andamento termina no tempo antigo)."""
        params = CENARIOS[cenario]
        for m in self.maquinas:
            m.p = params[m.endereco]
        self.cenario = cenario

    def _eventos(self, m: Maquina, dt: float) -> None:
        ev, r = self.eventos, self.rng

        for attr, nome in (("falha_t", "falha reparada"), ("emergencia_t", "emergência liberada"),
                           ("desligada_t", "religada"), ("sem_com_t", "comunicação restabelecida")):
            t = getattr(m, attr)
            if 0 < t < math.inf:
                t = max(0.0, t - dt)
                setattr(m, attr, t)
                if t == 0:
                    if attr == "falha_t":
                        m.codigo_falha = 0
                    self.registrar(m, nome)

        if m.em_ciclo and r.random() < dt / (m.p.mtbf_min * 60):
            codigo = r.choice([c for c in CODIGOS_FALHA if c])
            duracao = r.uniform(*m.p.reparo_s)
            m.iniciar_falha(duracao, codigo)
            self.registrar(m, f"FALHA {codigo} ({CODIGOS_FALHA[codigo]}), reparo ~{duracao:.0f} s")
        if not m.emergencia and self._sorteio(ev.emergencia_h, dt):
            m.emergencia_t = r.uniform(*ev.emergencia_s)
            self.registrar(m, f"EMERGÊNCIA acionada (~{m.emergencia_t:.0f} s)")
        if m.ligada and self._sorteio(ev.pausa_h, dt):
            m.desligada_t = r.uniform(*ev.pausa_s)
            self.registrar(m, f"desligada pelo operador (~{m.desligada_t:.0f} s)")
        if not m.sem_comunicacao and self._sorteio(ev.sem_com_h, dt):
            m.sem_com_t = r.uniform(*ev.sem_com_s)
            self.registrar(m, f"SEM COMUNICAÇÃO (~{m.sem_com_t:.0f} s)")

    def _produzir_e_entregar(self, i: int, dt: float) -> None:
        m = self.maquinas[i]
        if not m.operando:
            return
        if m.fase is Fase.PRODUZINDO:
            m.restante_ciclo -= dt
            if m.restante_ciclo > 0:
                return
            m.contador = (m.contador + 1) & 0xFFFFFFFF
            if m.peca_refugo:  # refugo sai por uma calha própria, não ocupa a saída
                m.refugo = (m.refugo + 1) & 0xFFFF
                m.fase = Fase.AGUARDANDO
                return
            m.fase = Fase.BLOQUEADA  # peça pronta: tenta entregar abaixo
        if m.fase is Fase.BLOQUEADA:
            if i == len(self.maquinas) - 1:
                self.saida_linha += 1
            elif self.filas[i + 1] < self.capacidade_fila:
                self.filas[i + 1] += 1
            else:
                return  # continua bloqueada
            m.fase = Fase.AGUARDANDO

    def _iniciar_ciclo(self, i: int) -> None:
        m = self.maquinas[i]
        if not (m.operando and m.fase is Fase.AGUARDANDO and self.peca_na_entrada(i)):
            return
        if i > 0:
            self.filas[i] -= 1
        m.fase = Fase.PRODUZINDO
        m.restante_ciclo = max(1.0, self.rng.gauss(m.p.ciclo_s, m.p.ciclo_dp))
        m.peca_refugo = self.rng.random() < m.p.p_refugo


# --- validação offline do modelo ---------------------------------------------------

def _estado_aproximado(linha: Linha, i: int) -> str:
    """Mesma prioridade do coletor, mas lendo direto do modelo (só para o relatório)."""
    m = linha.maquinas[i]
    if m.emergencia:
        return "emergência"
    if m.falha:
        return "falha"
    if not m.ligada:
        return "desligada"
    if m.em_ciclo:
        return "produzindo"
    if linha.saida_ocupada(i):
        return "bloqueada"
    if not linha.peca_na_entrada(i):
        return "aguardando"
    return "parada?"


def main() -> None:
    import argparse
    from collections import Counter

    ap = argparse.ArgumentParser(description="Roda o modelo da linha sem Modbus e resume os estados.")
    ap.add_argument("--horas", type=float, default=8)
    ap.add_argument("--cenario", choices=CENARIOS, default="base")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--sem-eventos", action="store_true", help="sem emergência/pausa/queda de comunicação")
    a = ap.parse_args()

    linha = Linha(a.cenario, eventos=SEM_EVENTOS if a.sem_eventos else Eventos(), seed=a.seed)
    contagem = [Counter() for _ in linha.maquinas]
    passos = int(a.horas * 3600 / DT)
    for _ in range(passos):
        linha.passo()
        for i in range(len(linha.maquinas)):
            contagem[i][_estado_aproximado(linha, i)] += 1

    estados = ["produzindo", "falha", "bloqueada", "aguardando", "emergência", "desligada", "parada?"]
    print(f"Cenário {a.cenario}, {a.horas:g} h simuladas, seed {a.seed}: "
          f"{linha.saida_linha} peças boas ({linha.saida_linha / a.horas:.0f}/h)\n")
    print(f"{'Máquina':<16}" + "".join(f"{e[:10]:>11}" for e in estados) + f"{'ativo':>8}{'peças':>7}{'refugo':>7}")
    for i, m in enumerate(linha.maquinas):
        pct = {e: 100 * contagem[i][e] / passos for e in estados}
        ativo = pct["produzindo"] + pct["falha"]
        print(f"M{m.endereco} {m.nome:<13}" + "".join(f"{pct[e]:>10.1f}%" for e in estados)
              + f"{ativo:>7.1f}%{m.contador:>7}{m.refugo:>7}")


if __name__ == "__main__":
    main()

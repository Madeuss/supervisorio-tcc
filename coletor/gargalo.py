"""Indicadores por máquina e detecção do gargalo.

Gargalo = máquina com maior % de tempo ativo (produzindo + falha), confirmada pelo padrão:
as máquinas antes dela passam mais tempo bloqueadas do que aguardando, e as depois dela
passam mais tempo aguardando peça do que bloqueadas.

Os % são sobre o tempo *observado*: o tempo sem comunicação fica fora da conta, porque
não se sabe o que a máquina fez nele.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coletor.estados import Estado

ATIVOS = (Estado.PRODUZINDO, Estado.FALHA)


@dataclass
class Indicadores:
    endereco: int
    nome: str
    segundos: dict[Estado, float]

    @property
    def observado(self) -> float:
        return sum(s for e, s in self.segundos.items() if e is not Estado.SEM_COMUNICACAO)

    def pct(self, estado: Estado) -> float:
        return 100 * self.segundos.get(estado, 0.0) / self.observado if self.observado else 0.0

    @property
    def ativo_pct(self) -> float:
        return sum(self.pct(e) for e in ATIVOS)


@dataclass
class Evidencia:
    """Como uma vizinha do gargalo se comporta. `confirma is None` = sem dados para avaliar."""

    endereco: int
    nome: str
    posicao: str  # "antes" ou "depois" do gargalo
    bloqueada_pct: float
    aguardando_pct: float
    confirma: bool | None

    def texto(self) -> str:
        rotulo = f"M{self.endereco} {self.nome}"
        if self.confirma is None:
            return f"{rotulo}: sem dados suficientes"
        b, a = self.bloqueada_pct, self.aguardando_pct
        if self.posicao == "antes":
            texto = f"antes: bloqueada {b:.0f}% {'>' if self.confirma else '<='} aguardando {a:.0f}%"
        else:
            texto = f"depois: aguardando {a:.0f}% {'>' if self.confirma else '<='} bloqueada {b:.0f}%"
        return f"{rotulo} {texto} [{'confirma' if self.confirma else 'NÃO confirma'}]"


@dataclass
class Gargalo:
    endereco: int | None  # None = sem dados suficientes
    ativo_pct: float = 0.0
    confirmado: bool = False
    evidencias: list[Evidencia] = field(default_factory=list)
    segundo: tuple[int, float] | None = None  # (endereço, ativo %) do 2º colocado, para mostrar a margem


def calcular_indicadores(tempos: dict[int, dict[Estado, float]], nomes: dict[int, str]) -> list[Indicadores]:
    """`tempos` vem de `Banco.tempos_por_estado`. Retorna na ordem da linha."""
    return [Indicadores(m, nomes.get(m, f"M{m}"), tempos.get(m, {})) for m in sorted(nomes)]


def detectar_gargalo(indicadores: list[Indicadores], observacao_minima_s: float = 60) -> Gargalo:
    validos = [i for i in indicadores if i.observado >= observacao_minima_s]
    if not validos:
        return Gargalo(None)

    ranking = sorted(validos, key=lambda i: i.ativo_pct, reverse=True)
    g = ranking[0]
    resultado = Gargalo(g.endereco, g.ativo_pct)
    if len(ranking) > 1:
        resultado.segundo = (ranking[1].endereco, ranking[1].ativo_pct)

    posicao = indicadores.index(g)
    for k, ind in enumerate(indicadores):
        if k == posicao:
            continue
        lado = "antes" if k < posicao else "depois"
        bloq, aguard = ind.pct(Estado.BLOQUEADA), ind.pct(Estado.AGUARDANDO)
        if ind.observado < observacao_minima_s:
            confirma = None
        else:
            confirma = bloq > aguard if lado == "antes" else aguard > bloq
        resultado.evidencias.append(Evidencia(ind.endereco, ind.nome, lado, bloq, aguard, confirma))
    avaliadas = [e for e in resultado.evidencias if e.confirma is not None]
    resultado.confirmado = bool(avaliadas) and all(e.confirma for e in avaliadas)
    return resultado

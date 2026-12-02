"""Histórico em SQLite.

Em vez de guardar uma linha por leitura (5 máquinas x 86 400 s = 432 mil linhas/dia), o banco
guarda *intervalos de estado*: (máquina, estado, início, fim). O % do tempo em cada estado de
um período é a soma das durações recortadas ao período. O intervalo aberto tem o `fim`
atualizado a cada varredura, então se o coletor cair o histórico termina na última leitura.

Tabelas:
    maquinas       endereço e nome
    intervalos     estado de cada máquina ao longo do tempo
    producao       incrementos do contador de peças/refugo (uma linha por varredura com peça nova)
    leitura_atual  última leitura de cada máquina (para a tela em tempo real)

Tempos em segundos Unix (UTC), REAL. O modo WAL deixa a API ler enquanto o coletor grava.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from coletor.estados import Estado

VERSAO_ESQUEMA = 1

ESQUEMA = """
CREATE TABLE IF NOT EXISTS maquinas (
    endereco INTEGER PRIMARY KEY,
    nome     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS intervalos (
    id           INTEGER PRIMARY KEY,
    maquina      INTEGER NOT NULL REFERENCES maquinas(endereco),
    estado       TEXT    NOT NULL,   -- nome do Estado (PRODUZINDO, FALHA, ...)
    codigo_falha INTEGER,            -- só quando estado = FALHA
    inicio       REAL    NOT NULL,
    fim          REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_intervalos_periodo ON intervalos (fim, inicio);
CREATE TABLE IF NOT EXISTS producao (
    id      INTEGER PRIMARY KEY,
    maquina INTEGER NOT NULL REFERENCES maquinas(endereco),
    ts      REAL    NOT NULL,
    pecas   INTEGER NOT NULL,        -- peças concluídas desde a leitura anterior (inclui refugo)
    refugo  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_producao_ts ON producao (ts);
CREATE TABLE IF NOT EXISTS leitura_atual (
    maquina      INTEGER PRIMARY KEY REFERENCES maquinas(endereco),
    ts           REAL    NOT NULL,
    estado       TEXT    NOT NULL,
    entradas     TEXT,               -- bits DI0..DI5 como "100110"; NULL sem comunicação
    contador     INTEGER,
    refugo       INTEGER,
    codigo_falha INTEGER
);
"""


@dataclass
class _Aberto:
    id: int
    estado: Estado
    codigo_falha: int | None
    fim: float


class Banco:
    def __init__(self, caminho: str | Path = ":memory:", somente_leitura: bool = False):
        """`somente_leitura=True` é o modo da API: não cria nada e falha se o arquivo não existir."""
        self._abertos: dict[int, _Aberto] = {}
        if somente_leitura:
            if not Path(caminho).is_file():
                raise FileNotFoundError(caminho)
            self.con = sqlite3.connect(f"{Path(caminho).resolve().as_uri()}?mode=ro", uri=True)
            return
        if str(caminho) != ":memory:":
            Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(caminho))
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.executescript(ESQUEMA)
        self.con.execute(f"PRAGMA user_version={VERSAO_ESQUEMA}")
        self.con.commit()

    def fechar(self) -> None:
        self.con.commit()
        self.con.close()

    def commit(self) -> None:
        self.con.commit()

    # --- escrita (coletor) ------------------------------------------------------------

    def registrar_maquinas(self, nomes: dict[int, str]) -> None:
        self.con.executemany(
            "INSERT INTO maquinas (endereco, nome) VALUES (?, ?) "
            "ON CONFLICT (endereco) DO UPDATE SET nome = excluded.nome",
            nomes.items(),
        )

    def registrar_estado(self, maquina: int, estado: Estado, codigo_falha: int | None,
                         ts: float, lacuna_max: float) -> None:
        """Estende o intervalo aberto ou abre outro.

        Se passou mais de `lacuna_max` s desde a última leitura (coletor parado), o intervalo
        anterior fica fechado onde estava: esse buraco não é contado como estado nenhum.
        """
        if estado is not Estado.FALHA:
            codigo_falha = None
        ab = self._abertos.get(maquina)
        continuo = ab is not None and ts - ab.fim <= lacuna_max
        if continuo and ab.estado is estado and ab.codigo_falha == codigo_falha:
            self.con.execute("UPDATE intervalos SET fim = ? WHERE id = ?", (ts, ab.id))
            ab.fim = ts
            return
        if continuo:
            self.con.execute("UPDATE intervalos SET fim = ? WHERE id = ?", (ts, ab.id))
        cur = self.con.execute(
            "INSERT INTO intervalos (maquina, estado, codigo_falha, inicio, fim) VALUES (?, ?, ?, ?, ?)",
            (maquina, estado.name, codigo_falha, ts, ts),
        )
        self._abertos[maquina] = _Aberto(cur.lastrowid, estado, codigo_falha, ts)

    def registrar_producao(self, maquina: int, ts: float, pecas: int, refugo: int) -> None:
        if pecas or refugo:
            self.con.execute("INSERT INTO producao (maquina, ts, pecas, refugo) VALUES (?, ?, ?, ?)",
                             (maquina, ts, pecas, refugo))

    def atualizar_leitura_atual(self, maquina: int, ts: float, estado: Estado, entradas: list[bool] | None,
                                contador: int | None, refugo: int | None, codigo_falha: int | None) -> None:
        bits = None if entradas is None else "".join("1" if b else "0" for b in entradas)
        self.con.execute(
            "INSERT INTO leitura_atual (maquina, ts, estado, entradas, contador, refugo, codigo_falha) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (maquina) DO UPDATE SET "
            "ts = excluded.ts, estado = excluded.estado, entradas = excluded.entradas, "
            "contador = excluded.contador, refugo = excluded.refugo, codigo_falha = excluded.codigo_falha",
            (maquina, ts, estado.name, bits, contador, refugo, codigo_falha),
        )

    # --- consultas (coletor e, depois, a API) ----------------------------------------

    def nomes(self) -> dict[int, str]:
        return dict(self.con.execute("SELECT endereco, nome FROM maquinas ORDER BY endereco"))

    def tempos_por_estado(self, t0: float, t1: float) -> dict[int, dict[Estado, float]]:
        """Segundos em cada estado, por máquina, dentro de [t0, t1]."""
        tempos: dict[int, dict[Estado, float]] = {m: {} for m in self.nomes()}
        for maquina, estado, segundos in self.con.execute(
            "SELECT maquina, estado, SUM(MIN(fim, :t1) - MAX(inicio, :t0)) FROM intervalos "
            "WHERE fim > :t0 AND inicio < :t1 GROUP BY maquina, estado",
            {"t0": t0, "t1": t1},
        ):
            tempos.setdefault(maquina, {})[Estado[estado]] = segundos
        return tempos

    def producao(self, t0: float, t1: float) -> dict[int, tuple[int, int]]:
        """(peças, refugo) de cada máquina em (t0, t1]."""
        prod = {m: (0, 0) for m in self.nomes()}
        for maquina, pecas, refugo in self.con.execute(
            "SELECT maquina, SUM(pecas), SUM(refugo) FROM producao WHERE ts > ? AND ts <= ? GROUP BY maquina",
            (t0, t1),
        ):
            prod[maquina] = (pecas, refugo)
        return prod

    def novas_pecas_boas(self, maquina: int, inicio: float, ultimo_id: int) -> tuple[int, int]:
        """Retorna o novo cursor e as peças boas registradas desde a última consulta."""
        return self.con.execute(
            "SELECT COALESCE(MAX(id), :ultimo), COALESCE(SUM(MAX(pecas - refugo, 0)), 0) "
            "FROM producao WHERE maquina = :maquina AND ts >= :inicio AND id > :ultimo",
            {"maquina": maquina, "inicio": inicio, "ultimo": ultimo_id},
        ).fetchone()

    def leituras_atuais(self) -> list[sqlite3.Row]:
        cur = self.con.cursor()
        cur.row_factory = sqlite3.Row
        return cur.execute("SELECT * FROM leitura_atual ORDER BY maquina").fetchall()

    def estado_desde(self) -> dict[int, float]:
        """Início do intervalo de estado mais recente de cada máquina (há quanto tempo está assim)."""
        return dict(self.con.execute(
            "SELECT maquina, inicio FROM intervalos WHERE id IN (SELECT MAX(id) FROM intervalos GROUP BY maquina)"
        ))

    def cobertura(self, t0: float, t1: float) -> tuple[float, float] | None:
        """Primeiro e último instante com dados dentro de [t0, t1]."""
        ini, fim = self.con.execute(
            "SELECT MIN(MAX(inicio, :t0)), MAX(MIN(fim, :t1)) FROM intervalos WHERE fim > :t0 AND inicio < :t1",
            {"t0": t0, "t1": t1},
        ).fetchone()
        return None if ini is None else (ini, fim)

    def linha_do_tempo(self, t0: float, t1: float, segmentos: int = 600) -> dict[int, list[tuple]]:
        """Estado ao longo de [t0, t1] em até `segmentos` fatias, por máquina.

        Cada fatia leva o estado que mais ocupou aquele trecho; fatias vizinhas iguais são
        emendadas. Trecho sem dado nenhum (coletor parado) fica de fora. Retorna listas de
        (inicio, fim, estado, codigo_falha).
        """
        largura = max((t1 - t0) / segmentos, 1.0)
        n = max(1, int((t1 - t0) // largura) + 1)
        ocupacao: dict[int, list[dict]] = {m: [{} for _ in range(n)] for m in self.nomes()}
        for maquina, estado, codigo, inicio, fim in self.con.execute(
            "SELECT maquina, estado, codigo_falha, MAX(inicio, :t0), MIN(fim, :t1) FROM intervalos "
            "WHERE fim > :t0 AND inicio < :t1 ORDER BY inicio", {"t0": t0, "t1": t1},
        ):
            fatias = ocupacao.setdefault(maquina, [{} for _ in range(n)])
            k = int((inicio - t0) // largura)
            while k < n and t0 + k * largura < fim:
                a, b = max(inicio, t0 + k * largura), min(fim, t0 + (k + 1) * largura)
                if b > a:
                    chave = (estado, codigo)
                    fatias[k][chave] = fatias[k].get(chave, 0.0) + (b - a)
                k += 1

        resultado: dict[int, list[tuple]] = {}
        for maquina, fatias in ocupacao.items():
            trechos: list[list] = []
            for k, ocup in enumerate(fatias):
                if not ocup:
                    continue
                estado, codigo = max(ocup, key=ocup.get)
                ini, fim = t0 + k * largura, min(t1, t0 + (k + 1) * largura)
                if trechos and trechos[-1][2] == estado and trechos[-1][3] == codigo and trechos[-1][1] >= ini - 1e-6:
                    trechos[-1][1] = fim
                else:
                    trechos.append([ini, fim, estado, codigo])
            resultado[maquina] = [tuple(t) for t in trechos]
        return resultado

    def ocorrencias(self, t0: float, t1: float) -> list[tuple[int, str, int | None, int, float]]:
        """(maquina, estado, codigo_falha, quantas vezes começou no período, segundos no período)."""
        return self.con.execute(
            "SELECT maquina, estado, codigo_falha, SUM(inicio >= :t0), SUM(MIN(fim, :t1) - MAX(inicio, :t0)) "
            "FROM intervalos WHERE fim > :t0 AND inicio < :t1 GROUP BY maquina, estado, codigo_falha "
            "ORDER BY maquina, estado", {"t0": t0, "t1": t1},
        ).fetchall()

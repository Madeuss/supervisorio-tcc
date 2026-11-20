#!/usr/bin/env python3
"""
Simulação da arquitetura do TCC (Grupo 35):
  Processo -> MODBUS -> SCADA -> MQTT -> Node-RED -> MES (Python/SQLite) -> Dashboard -> RAG

Tudo roda só com a biblioteca padrão. Os componentes de rede (MODBUS, MQTT) são
emulados em memória; o "LLM" do RAG é substituído por uma resposta em template.
Uso:  python3 simulacao_tcc.py [--segundos 3600] [--seed 42]
"""
import argparse, json, math, random, re, sqlite3, unicodedata
from collections import Counter, deque

ESTADOS = {0: "Aguardando (starved)", 1: "Produzindo", 2: "Falha", 3: "Bloqueada"}
POLL = 5          # SCADA lê os registradores a cada 5 s
CAP_BUFFER = 5    # capacidade dos buffers entre estações


# ----------------------------------------------------------------- PROCESSO
class Estacao:
    def __init__(self, idx, nome, ct, sd, p_falha, defeito, operadores):
        self.idx, self.nome, self.ct, self.sd = idx, nome, ct, sd
        self.p_falha, self.defeito = p_falha, defeito
        self.operadores = operadores
        self.estado, self.timer = 0, 0
        self.pecas = self.defeitos = 0
        self.operador = operadores[0]

    def novo_ciclo(self, rng):
        return max(1, round(rng.gauss(self.ct, self.sd)))


class Linha:
    def __init__(self, rng):
        self.rng = rng
        self.est = [
            Estacao(0, "Alimentação",   4.0, 0.6, 1 / 2500, 0.00, [101, 102]),
            Estacao(1, "Processamento", 9.0, 1.2, 1 / 900,  0.00, [201, 202]),
            Estacao(2, "Inspeção",      5.0, 0.8, 1 / 1800, 0.04, [301, 302]),
            Estacao(3, "Embalagem",     3.5, 0.5, 1 / 3000, 0.00, [401, 402]),
        ]
        self.buf = [None] + [0] * 3          # buf[i] = fila de entrada da estação i
        self.saida = 0
        self.t = 0

    def passo(self, turno_trocou):
        r = self.rng
        for e in reversed(self.est):
            if turno_trocou:
                e.operador = e.operadores[1]
            if e.estado == 2:                              # em reparo
                e.timer -= 1
                if e.timer <= 0:
                    e.estado = 0
                continue
            if e.estado == 1:                              # produzindo
                if r.random() < e.p_falha:
                    e.estado, e.timer = 2, r.randint(20, 60)
                    continue
                e.timer -= 1
                if e.timer <= 0:
                    e.estado = 3                           # tenta entregar
            if e.estado == 3:                              # bloqueada: tenta empurrar
                if e.idx == len(self.est) - 1:
                    ok = True
                    self.saida += 1
                else:
                    ok = self.buf[e.idx + 1] < CAP_BUFFER
                    if ok:
                        self.buf[e.idx + 1] += 1
                if ok:
                    e.pecas += 1
                    if r.random() < e.defeito:
                        e.defeitos += 1
                    e.estado = 0
            if e.estado == 0:                              # aguardando insumo
                if e.idx == 0 or self.buf[e.idx] > 0:
                    if e.idx > 0:
                        self.buf[e.idx] -= 1
                    e.estado, e.timer = 1, e.novo_ciclo(r)
        self.t += 1


# ------------------------------------------------------------------- MODBUS
class EscravoModbus:
    """Mapa de registradores (holding): 0 estado | 1 peças | 2 defeitos | 3 operador | 4 buffer entrada"""
    def __init__(self, est, linha, rng):
        self.est, self.linha, self.rng = est, linha, rng

    def read_holding_registers(self, addr, count):
        if self.rng.random() < 0.005:
            raise TimeoutError("Modbus timeout")
        e = self.est
        buf = 0 if e.idx == 0 else self.linha.buf[e.idx]
        regs = [e.estado, e.pecas, e.defeitos, e.operador, buf]
        return regs[addr:addr + count]


# --------------------------------------------------------------------- MQTT
class BrokerMQTT:
    def __init__(self):
        self.subs, self.n_msgs = [], 0

    @staticmethod
    def _casa(filtro, topico):
        f, t = filtro.split("/"), topico.split("/")
        for i, p in enumerate(f):
            if p == "#":
                return True
            if i >= len(t) or (p != "+" and p != t[i]):
                return False
        return len(f) == len(t)

    def subscribe(self, filtro, cb):
        self.subs.append((filtro, cb))

    def publish(self, topico, payload):
        self.n_msgs += 1
        for filtro, cb in self.subs:
            if self._casa(filtro, topico):
                cb(topico, payload)


# ----------------------------------------------------------------- NODE-RED
class FluxoNodeRED:
    """parse -> validar -> enriquecer -> encaminhar ao MES"""
    def __init__(self, broker, nomes):
        self.broker, self.nomes = broker, nomes
        self.descartadas = 0
        broker.subscribe("planta/+/telemetria", self.on_msg)

    def on_msg(self, topico, payload):
        msg = json.loads(payload)                                   # nó "json"
        r = msg["regs"]
        if r[0] not in ESTADOS or r[1] < 0 or r[2] > r[1]:          # nó "function" (validação)
            self.descartadas += 1
            return
        sid = int(topico.split("/")[1])
        msg.update(estacao=sid, nome=self.nomes[sid],               # enriquecimento
                   estado=ESTADOS[r[0]])
        self.broker.publish("mes/ingest", json.dumps(msg))          # nó "mqtt out"


# --------------------------------------------------------------------- SCADA
class Scada:
    def __init__(self, broker, escravos):
        self.broker, self.escravos = broker, escravos
        self.erros = 0

    def varrer(self, t):
        for sid, esc in enumerate(self.escravos):
            try:
                regs = esc.read_holding_registers(0, 5)
            except TimeoutError:
                self.erros += 1
                continue
            self.broker.publish(f"planta/{sid}/telemetria", json.dumps({"t": t, "regs": regs}))


# ---------------------------------------------------------------------- MES
class MES:
    def __init__(self, broker):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("""CREATE TABLE eventos(t INT, estacao INT, nome TEXT, estado INT,
                           pecas INT, defeitos INT, operador INT, buffer INT)""")
        broker.subscribe("mes/ingest", self.ingest)

    def ingest(self, _, payload):
        m = json.loads(payload)
        r = m["regs"]
        self.db.execute("INSERT INTO eventos VALUES(?,?,?,?,?,?,?,?)",
                        (m["t"], m["estacao"], m["nome"], r[0], r[1], r[2], r[3], r[4]))

    def indicadores(self, duracao):
        out = []
        for sid, nome in self.db.execute("SELECT DISTINCT estacao, nome FROM eventos ORDER BY 1").fetchall():
            q = lambda sql, *a: self.db.execute(sql, (sid, *a)).fetchone()[0]
            n = q("SELECT COUNT(*) FROM eventos WHERE estacao=?")
            cont = {s: q("SELECT COUNT(*) FROM eventos WHERE estacao=? AND estado=?", s) for s in ESTADOS}
            pecas = q("SELECT MAX(pecas) FROM eventos WHERE estacao=?")
            defs = q("SELECT MAX(defeitos) FROM eventos WHERE estacao=?")
            op = q("SELECT operador FROM eventos WHERE estacao=? ORDER BY t DESC LIMIT 1")
            buf = q("SELECT AVG(buffer) FROM eventos WHERE estacao=?")
            out.append(dict(
                estacao=sid, nome=nome, pecas=pecas, defeitos=defs, operador=op,
                pct={ESTADOS[s]: 100 * c / n for s, c in cont.items()},
                utilizacao=100 * cont[1] / n,
                disponibilidade=100 * (1 - cont[2] / n),
                qualidade=100 * (1 - defs / pecas) if pecas else 100.0,
                buffer_medio=buf,
                vazao_h=pecas * 3600 / duracao))
        return out


def detectar_gargalo(ind):
    # critério: maior utilização + maior fila a montante (a estação 0 não tem fila)
    return max(ind, key=lambda i: i["utilizacao"] + 10 * i["buffer_medio"])


# ---------------------------------------------------------------------- RAG
def _norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in s if unicodedata.category(c) != "Mn"))

STOP = set("a o as os de da do das dos e em um uma que qual quais quem quanto quantas quantos "
           "esta estao esta foi sao para por com no na nos nas se".split())

class RAG:
    """Recuperação TF-IDF sobre documentos gerados a partir do MES.
    Em produção: embeddings + vector store (LangChain) e um LLM para redigir a resposta."""
    def __init__(self, docs):
        self.docs = docs
        self.tok = [[w for w in _norm(d).split() if w not in STOP] for d in docs]
        n = len(docs)
        df = Counter(w for t in self.tok for w in set(t))
        self.idf = {w: math.log((1 + n) / (1 + c)) + 1 for w, c in df.items()}

    def _vec(self, toks):
        c = Counter(toks)
        return {w: f * self.idf.get(w, 0) for w, f in c.items()}

    @staticmethod
    def _cos(a, b):
        dot = sum(v * b.get(k, 0) for k, v in a.items())
        na, nb = math.sqrt(sum(v * v for v in a.values())), math.sqrt(sum(v * v for v in b.values()))
        return dot / (na * nb) if na and nb else 0

    def perguntar(self, q, k=1):
        qv = self._vec([w for w in _norm(q).split() if w not in STOP])
        ranking = sorted(((self._cos(qv, self._vec(t)), i) for i, t in enumerate(self.tok)), reverse=True)
        return [(s, self.docs[i]) for s, i in ranking[:k]]


def montar_base(ind, gargalo, total, duracao):
    docs = [f"Resumo geral: a linha produziu {total} peças em {duracao/3600:.1f} hora(s). "
            f"O gargalo identificado é a estação {gargalo['nome']} com utilização de "
            f"{gargalo['utilizacao']:.1f} por cento e fila média de {gargalo['buffer_medio']:.1f} peças a montante."]
    for i in ind:
        docs.append(
            f"Estação {i['nome']}: operador atual {i['operador']}. Produziu {i['pecas']} peças, "
            f"{i['defeitos']} defeituosas, qualidade {i['qualidade']:.1f} por cento. "
            f"Estado de operação: produzindo {i['pct']['Produzindo']:.1f} por cento, falha "
            f"{i['pct']['Falha']:.1f} por cento, bloqueada {i['pct']['Bloqueada']:.1f} por cento, "
            f"aguardando {i['pct']['Aguardando (starved)']:.1f} por cento do tempo. "
            f"Vazão de {i['vazao_h']:.0f} peças por hora.")
    return docs


# --------------------------------------------------------------------- MAIN
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--segundos", type=int, default=3600)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--saida", default="/mnt/user-data/outputs")
    a = ap.parse_args()
    rng = random.Random(a.seed)

    linha = Linha(rng)
    broker = BrokerMQTT()
    nomes = [e.nome for e in linha.est]
    nodered = FluxoNodeRED(broker, nomes)
    mes = MES(broker)
    scada = Scada(broker, [EscravoModbus(e, linha, rng) for e in linha.est])

    serie = []
    for t in range(1, a.segundos + 1):
        linha.passo(turno_trocou=(t == a.segundos // 2))
        if t % POLL == 0:
            scada.varrer(t)
        if t % 60 == 0:
            serie.append((t / 60, linha.saida))

    ind = mes.indicadores(a.segundos)
    garg = detectar_gargalo(ind)
    cap_teorica = [3600 / e.ct for e in linha.est]

    L = []
    L.append("=" * 74)
    L.append(f"SIMULAÇÃO DA ARQUITETURA DO TCC — {a.segundos}s simulados, seed {a.seed}")
    L.append("=" * 74)
    L.append(f"Peças finalizadas: {linha.saida}  |  Vazão da linha: {linha.saida*3600/a.segundos:.0f} peças/h")
    L.append(f"MQTT: {broker.n_msgs} mensagens | Node-RED descartou {nodered.descartadas} | "
             f"SCADA: {scada.erros} timeouts MODBUS")
    L.append("")
    L.append(f"{'Estação':<15}{'Peças':>6}{'Def.':>5}{'Util.%':>8}{'Disp.%':>8}{'Qual.%':>8}"
             f"{'Fila':>6}{'Cap.teór/h':>12}{'Vazão/h':>9}")
    for i, c in zip(ind, cap_teorica):
        L.append(f"{i['nome']:<15}{i['pecas']:>6}{i['defeitos']:>5}{i['utilizacao']:>8.1f}"
                 f"{i['disponibilidade']:>8.1f}{i['qualidade']:>8.1f}{i['buffer_medio']:>6.1f}"
                 f"{c:>12.0f}{i['vazao_h']:>9.0f}")
    L.append("")
    L.append(f">> GARGALO DETECTADO: {garg['nome']}")
    L.append("")
    L.append("Distribuição de estados (% das amostras):")
    for i in ind:
        L.append(f"  {i['nome']:<15}" + "  ".join(f"{k.split()[0]}={v:4.1f}" for k, v in i["pct"].items()))
    L.append("")
    L.append("Consultas ao assistente (RAG):")
    rag = RAG(montar_base(ind, garg, linha.saida, a.segundos))
    for q in ["Qual é o gargalo da produção?",
              "Quem é o operador da estação Processamento?",
              "Quantas peças defeituosas a Inspeção teve?",
              "Qual o tempo de falha da Embalagem?"]:
        sc, doc = rag.perguntar(q)[0]
        L.append(f"  P: {q}\n  R: {doc}\n     (similaridade {sc:.2f})\n")
    rel = "\n".join(L)
    print(rel)
    open(f"{a.saida}/relatorio_simulacao.txt", "w", encoding="utf-8").write(rel)

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
        ax[0].plot([s[0] for s in serie], [s[1] for s in serie])
        ax[0].set(title="Peças finalizadas (acumulado)", xlabel="min", ylabel="peças")
        base = [0] * len(ind)
        for est in ESTADOS.values():
            vals = [i["pct"][est] for i in ind]
            ax[1].bar(nomes, vals, bottom=base, label=est)
            base = [b + v for b, v in zip(base, vals)]
        ax[1].set(title="Estado por estação (%)", ylim=(0, 100))
        ax[1].legend(fontsize=7)
        plt.tight_layout()
        plt.savefig(f"{a.saida}/dashboard_simulacao.png", dpi=130)
        print("Gráfico salvo.")
    except ImportError:
        print("matplotlib indisponível — gráfico não gerado.")


if __name__ == "__main__":
    main()

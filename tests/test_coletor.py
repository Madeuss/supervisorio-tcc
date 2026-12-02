"""Testes do coletor: banco, debounce, contadores e gargalo de ponta a ponta.

O Modbus é trocado por um leitor que lê direto do modelo da linha, e o relógio é falso:
2 h de linha rodam em poucos segundos.
"""

import math
import unittest

import mapa
from coletor.banco import Banco
from coletor.coleta import Coletor, incremento
from coletor.estados import Estado
from coletor.gargalo import Indicadores, calcular_indicadores, detectar_gargalo
from simulador.escravos import entradas_discretas, quem_responde, registradores_entrada
from simulador.modelo import DT, SEM_EVENTOS, Linha


class LeitorSimulado:
    """Mesma interface do LeitorModbus, lendo do modelo com as regras do barramento do simulador:
    responde quem está naquele endereço agora; cabo desconectado ou conflito de endereço não respondem."""

    def __init__(self, linha: Linha):
        self.linha = linha

    def iniciar_varredura(self):
        return True

    def _indice(self, escravo):
        return quem_responde(self.linha, escravo)

    def ler_entradas_discretas(self, escravo, endereco, quantidade):
        i = self._indice(escravo)
        return None if i is None else entradas_discretas(self.linha, i)

    def ler_registradores_entrada(self, escravo, endereco, quantidade):
        i = self._indice(escravo)
        return None if i is None else registradores_entrada(self.linha.maquinas[i])


T0 = 1_800_000_000.0  # relógio falso (s Unix)


def montar(cenario="base", seed=7, **kw):
    linha = Linha(cenario, eventos=SEM_EVENTOS, seed=seed)
    banco = Banco()
    banco.registrar_maquinas(mapa.NOMES)
    return linha, banco, Coletor(LeitorSimulado(linha), banco, **kw)


def avancar(linha, coletor, segundos, t_inicial):
    """Roda a linha e varre a cada 1 s. Retorna o ts da última varredura."""
    ts = t_inicial
    for k in range(segundos):
        for _ in range(round(1 / DT)):
            linha.passo()
        ts = t_inicial + k
        coletor.varrer(ts)
    return ts


class TestLinhaHibrida(unittest.TestCase):
    def test_coleta_as_duas_fontes_no_mesmo_banco(self):
        externa = Linha(eventos=SEM_EVENTOS, seed=1)
        python = Linha(eventos=SEM_EVENTOS, seed=2, m1_externa=True)
        banco = Banco()
        self.addCleanup(banco.fechar)
        banco.registrar_maquinas(mapa.NOMES)
        coletor = Coletor(LeitorSimulado(python), banco,
                          leitores_por_endereco={1: LeitorSimulado(externa)})

        externa.maquinas[0].contador = 90
        coletor.varrer(T0)
        externa.maquinas[0].contador = 94
        externa.maquinas[0].refugo = 1
        coletor.varrer(T0 + 1)

        leituras = {r["maquina"]: r["contador"] for r in banco.leituras_atuais()}
        self.assertEqual(leituras, {1: 94, 2: 0, 3: 0, 4: 0, 5: 0})
        self.assertEqual(banco.producao(T0, T0 + 1)[1], (4, 1))

        externa.maquinas[0].sem_com_t = math.inf
        for i in range(2, 5):
            coletor.varrer(T0 + i)
        leituras = {r["maquina"]: r["estado"] for r in banco.leituras_atuais()}
        self.assertEqual(leituras[1], "SEM_COMUNICACAO")
        self.assertEqual(leituras[2], "AGUARDANDO")

    def test_fluxo_considera_pecas_boas_da_sessao_uma_vez(self):
        banco = Banco()
        self.addCleanup(banco.fechar)
        banco.registrar_maquinas(mapa.NOMES)
        banco.registrar_producao(1, T0 - 5, 10, 0)
        banco.registrar_producao(2, T0 + 1, 20, 0)
        banco.registrar_producao(1, T0 + 1, 4, 1)
        banco.registrar_producao(1, T0 + 1, 2, 0)
        cursor, pecas = banco.novas_pecas_boas(1, T0, 0)
        self.assertEqual(pecas, 5)
        self.assertEqual(banco.novas_pecas_boas(1, T0, cursor), (cursor, 0))


class TestPontaAPonta(unittest.TestCase):
    def gargalo(self, cenario):
        linha, banco, coletor = montar(cenario)
        fim = avancar(linha, coletor, 2 * 3600, T0)
        ind = calcular_indicadores(banco.tempos_por_estado(T0, fim), banco.nomes())
        return detectar_gargalo(ind), banco, linha, fim

    def test_base_aponta_processamento_confirmado(self):
        g, *_ = self.gargalo("base")
        self.assertEqual(g.endereco, 2, g)
        self.assertTrue(g.confirmado, g.evidencias)

    def test_melhoria_aponta_inspecao_confirmado(self):
        g, *_ = self.gargalo("melhoria")
        self.assertEqual(g.endereco, 4, g)
        self.assertTrue(g.confirmado, g.evidencias)

    def test_tempo_total_bate_com_o_periodo(self):
        _, banco, _, fim = self.gargalo("base")
        for m, tempos in banco.tempos_por_estado(T0, fim).items():
            self.assertAlmostEqual(sum(tempos.values()), fim - T0, places=6, msg=f"M{m}")

    def test_producao_gravada_bate_com_os_contadores(self):
        linha, banco, coletor = montar()
        coletor.varrer(T0)  # referência (contadores ainda em 0)
        fim = avancar(linha, coletor, 1800, T0 + 1)
        prod = banco.producao(T0, fim)
        for m in linha.maquinas:
            self.assertEqual(prod[m.endereco], (m.contador, m.refugo), m.nome)

    def test_leitura_atual(self):
        linha, banco, coletor = montar()
        avancar(linha, coletor, 30, T0)
        atuais = banco.leituras_atuais()
        self.assertEqual([r["maquina"] for r in atuais], list(mapa.ENDERECOS))
        self.assertEqual(atuais[0]["contador"], linha.maquinas[0].contador)


class TestSemComunicacao(unittest.TestCase):
    def test_debounce_mantem_estado_e_depois_marca_sem_comunicacao(self):
        linha, banco, coletor = montar(falhas_para_sem_com=3)
        ts = avancar(linha, coletor, 10, T0)
        m3 = linha.maquinas[2]

        m3.sem_com_t = math.inf  # 2 varreduras sem resposta: tolerado
        ts = avancar(linha, coletor, 2, ts + 1)
        self.assertNotIn(Estado.SEM_COMUNICACAO, banco.tempos_por_estado(T0, ts + 1)[3])

        ts = avancar(linha, coletor, 5, ts + 1)  # agora passa do limite
        m3.sem_com_t = 0.0
        ts = avancar(linha, coletor, 5, ts + 1)
        sem_com = banco.tempos_por_estado(T0, ts)[3][Estado.SEM_COMUNICACAO]
        self.assertAlmostEqual(sem_com, 5.0)  # 7 falhas seguidas: da 3ª até a volta
        atual = banco.leituras_atuais()[2]
        self.assertNotEqual(atual["estado"], Estado.SEM_COMUNICACAO.name)

    def test_tempo_sem_comunicacao_fica_fora_do_percentual(self):
        ind = Indicadores(1, "x", {Estado.PRODUZINDO: 50, Estado.AGUARDANDO: 50, Estado.SEM_COMUNICACAO: 900})
        self.assertAlmostEqual(ind.pct(Estado.PRODUZINDO), 50.0)


class TestBanco(unittest.TestCase):
    def setUp(self):
        self.banco = Banco()
        self.banco.registrar_maquinas({1: "A"})

    def test_recorta_intervalos_ao_periodo(self):
        b = self.banco
        for ts in range(0, 11):  # produzindo de 0 a 10
            b.registrar_estado(1, Estado.PRODUZINDO, None, ts, lacuna_max=5)
        for ts in range(11, 21):  # falha de 10 a 20
            b.registrar_estado(1, Estado.FALHA, 2, ts, lacuna_max=5)
        tempos = b.tempos_por_estado(5, 15)[1]
        self.assertEqual(tempos, {Estado.PRODUZINDO: 6.0, Estado.FALHA: 4.0})  # 5–11 e 11–15

    def test_lacuna_do_coletor_nao_conta_como_estado(self):
        b = self.banco
        for ts in (0, 1, 2):
            b.registrar_estado(1, Estado.PRODUZINDO, None, ts, lacuna_max=5)
        for ts in (100, 101):  # coletor ficou 98 s parado
            b.registrar_estado(1, Estado.PRODUZINDO, None, ts, lacuna_max=5)
        self.assertEqual(b.tempos_por_estado(0, 200)[1], {Estado.PRODUZINDO: 3.0})

    def test_codigo_de_falha_diferente_abre_novo_intervalo(self):
        b = self.banco
        b.registrar_estado(1, Estado.FALHA, 1, 0, lacuna_max=5)
        b.registrar_estado(1, Estado.FALHA, 3, 1, lacuna_max=5)
        b.registrar_estado(1, Estado.FALHA, 3, 2, lacuna_max=5)
        linhas = b.con.execute("SELECT codigo_falha, inicio, fim FROM intervalos ORDER BY id").fetchall()
        self.assertEqual(linhas, [(1, 0.0, 1.0), (3, 1.0, 2.0)])


class TestContador(unittest.TestCase):
    def test_incremento(self):
        self.assertEqual(incremento(10, 13, 32), 3)
        self.assertEqual(incremento(0xFFFF_FFFE, 1, 32), 3)  # estouro dos 32 bits
        self.assertEqual(incremento(65534, 2, 16), 4)  # estouro do refugo (16 bits)
        self.assertEqual(incremento(5000, 7, 32), 7)  # CLP reiniciado: recomeçou do zero


class TestGargalo(unittest.TestCase):
    def ind(self, end, prod, bloq, aguard):
        return Indicadores(end, f"M{end}", {Estado.PRODUZINDO: prod, Estado.BLOQUEADA: bloq,
                                             Estado.AGUARDANDO: aguard})

    def test_nao_confirmado_quando_padrao_nao_bate(self):
        inds = [self.ind(1, 50, 10, 40), self.ind(2, 90, 5, 5), self.ind(3, 60, 0, 40)]
        g = detectar_gargalo(inds)
        self.assertEqual(g.endereco, 2)
        self.assertFalse(g.confirmado)  # M1 mais aguardando que bloqueada

    def test_gargalo_na_primeira_maquina(self):
        inds = [self.ind(1, 95, 0, 5), self.ind(2, 60, 0, 40), self.ind(3, 50, 0, 50)]
        g = detectar_gargalo(inds)
        self.assertEqual((g.endereco, g.confirmado), (1, True))
        self.assertEqual(g.segundo[0], 2)

    def test_sem_dados(self):
        self.assertIsNone(detectar_gargalo([self.ind(1, 10, 0, 0)]).endereco)


if __name__ == "__main__":
    unittest.main()

"""Testes do modelo da linha, da camada Modbus do simulador e da derivação de estados.

    python -m unittest -v
"""

import asyncio
import unittest

import mapa
from coletor.estados import Estado, derivar_estado
from simulador.escravos import atualizar_registradores, entradas_discretas, quem_responde, registradores_entrada
from simulador.modelo import DT, SEM_EVENTOS, Fase, Linha, _estado_aproximado


def rodar(cenario: str, horas: float, seed: int = 7):
    linha = Linha(cenario, eventos=SEM_EVENTOS, seed=seed)
    passos = int(horas * 3600 / DT)
    pct = [dict.fromkeys(("produzindo", "falha", "bloqueada", "aguardando"), 0.0) for _ in linha.maquinas]
    for _ in range(passos):
        linha.passo()
        for i in range(len(linha.maquinas)):
            e = _estado_aproximado(linha, i)
            if e in pct[i]:
                pct[i][e] += 100 / passos
    return linha, pct


class TestModelo(unittest.TestCase):
    def assert_padrao_gargalo(self, pct, gargalo: int):
        ativo = [p["produzindo"] + p["falha"] for p in pct]
        self.assertEqual(ativo.index(max(ativo)), gargalo, f"ativo % = {ativo}")
        for i in range(gargalo):  # antes do gargalo: mais bloqueada que aguardando
            self.assertGreater(pct[i]["bloqueada"], pct[i]["aguardando"], f"M{i + 1}")
        for i in range(gargalo + 1, len(pct)):  # depois: mais aguardando que bloqueada
            self.assertGreater(pct[i]["aguardando"], pct[i]["bloqueada"], f"M{i + 1}")

    def test_gargalo_base_eh_processamento(self):
        _, pct = rodar("base", horas=4)
        self.assert_padrao_gargalo(pct, gargalo=1)

    def test_gargalo_melhoria_migra_para_inspecao(self):
        _, pct = rodar("melhoria", horas=4)
        self.assert_padrao_gargalo(pct, gargalo=3)

    def test_conservacao_de_pecas(self):
        linha, _ = rodar("base", horas=1)
        ms = linha.maquinas
        for i in range(len(ms) - 1):
            entregues = ms[i].contador - ms[i].refugo - (ms[i].fase is Fase.BLOQUEADA)
            consumidas = ms[i + 1].contador + (ms[i + 1].fase is Fase.PRODUZINDO)
            self.assertEqual(entregues, linha.filas[i + 1] + consumidas, f"entre M{i + 1} e M{i + 2}")

    def test_fila_respeita_capacidade(self):
        linha = Linha("base", capacidade_fila=3, eventos=SEM_EVENTOS, seed=1)
        for _ in range(20000):
            linha.passo()
            self.assertTrue(all(0 <= f <= 3 for f in linha.filas))

    def test_m1_externa_alimenta_m2_sem_perder_pecas_quando_fila_enche(self):
        linha = Linha(capacidade_fila=2, eventos=SEM_EVENTOS, seed=1, m1_externa=True)
        m1, m2 = linha.maquinas[:2]
        self.assertIsNone(quem_responde(linha, 1))
        linha.passo()
        self.assertIs(m2.fase, Fase.AGUARDANDO)

        linha.pecas_pendentes_m1 = 7
        linha.passo()
        self.assertIs(m2.fase, Fase.PRODUZINDO)
        self.assertEqual(linha.pecas_pendentes_m1, 5)
        for _ in range(2000):
            linha.passo()
            self.assertLessEqual(linha.filas[1], linha.capacidade_fila)

        self.assertEqual(m1.contador, 0)
        self.assertEqual(m2.contador, 7)
        self.assertIs(m2.fase, Fase.AGUARDANDO)
        self.assertEqual((linha.filas[1], linha.pecas_pendentes_m1), (0, 0))


class TestCamadaModbus(unittest.TestCase):
    def setUp(self):
        self.linha = Linha("base", eventos=SEM_EVENTOS, seed=1)

    def test_contador_32_bits_palavra_alta_primeiro(self):
        m = self.linha.maquinas[0]
        m.contador, m.refugo, m.codigo_falha = 0x0001_86A0, 12, 3  # 100000 peças
        self.assertEqual(registradores_entrada(m), [0x0001, 0x86A0, 12, 3])

    def test_entradas_discretas_refletem_o_modelo(self):
        m = self.linha.maquinas[1]
        m.iniciar_falha(10, 2)
        bits = entradas_discretas(self.linha, 1)
        self.assertTrue(bits[mapa.DI_LIGADA])
        self.assertTrue(bits[mapa.DI_FALHA])
        self.assertFalse(bits[mapa.DI_EM_CICLO])
        self.assertEqual(derivar_estado(bits), Estado.FALHA)

    def test_escravo_recusa_escrita(self):
        regs = [0] * 5
        for fc, valores in ((5, [True]), (6, [1]), (15, [True]), (16, [1, 2])):
            r = asyncio.run(atualizar_registradores(self.linha, 1, fc, 0, 0, len(valores), regs, valores))
            self.assertEqual(r, 1, f"FC{fc:02d} deveria dar exceção 01 (função ilegal)")
        self.assertEqual(regs, [0] * 5)

    def test_leitura_preenche_registradores(self):
        self.linha.maquinas[0].contador = 70000
        regs = [0] * 5
        asyncio.run(atualizar_registradores(self.linha, 1, 4, 0, 0, 4, regs, None))
        self.assertEqual((regs[0] << 16) | regs[1], 70000)


class TestEstados(unittest.TestCase):
    def bits(self, **kw):
        b = [False] * mapa.N_ENTRADAS_DISCRETAS
        nomes = {"ligada": mapa.DI_LIGADA, "emergencia": mapa.DI_EMERGENCIA, "falha": mapa.DI_FALHA,
                 "ciclo": mapa.DI_EM_CICLO, "peca": mapa.DI_PECA_ENTRADA, "saida": mapa.DI_SAIDA_OCUPADA}
        for k, v in kw.items():
            b[nomes[k]] = v
        return b

    def test_prioridades(self):
        casos = [
            (None, Estado.SEM_COMUNICACAO),
            (self.bits(ligada=True, emergencia=True, falha=True), Estado.EMERGENCIA),
            (self.bits(ligada=True, falha=True, ciclo=True), Estado.FALHA),
            (self.bits(ligada=False, peca=True), Estado.DESLIGADA),
            (self.bits(ligada=True, ciclo=True, saida=True), Estado.PRODUZINDO),
            (self.bits(ligada=True, peca=True, saida=True), Estado.BLOQUEADA),
            (self.bits(ligada=True), Estado.AGUARDANDO),
            (self.bits(ligada=True, peca=True), Estado.PARADA_NAO_JUSTIFICADA),
        ]
        for bits, esperado in casos:
            with self.subTest(esperado=esperado):
                self.assertEqual(derivar_estado(bits), esperado)


if __name__ == "__main__":
    unittest.main()

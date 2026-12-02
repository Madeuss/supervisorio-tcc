"""Teste do firmware em execução na serial virtual do Wokwi."""

import os
import unittest

from coletor.modbus import LeitorModbus, ler_maquina


@unittest.skipUnless(os.environ.get("TESTAR_M1_WOKWI") == "1", "requer o Wokwi em execução")
class TestEnderecoM1(unittest.TestCase):
    def setUp(self):
        self.leitor = LeitorModbus("rfc2217://127.0.0.1:4000", timeout=0.35)
        self.addCleanup(self.leitor.fechar)
        self.assertTrue(self.leitor.iniciar_varredura(), "RFC2217 da M1 indisponível")

    def test_responde_no_endereco_1(self):
        leitura = ler_maquina(self.leitor, 1)
        self.assertTrue(leitura.ok)
        self.assertEqual(len(leitura.entradas), 6)
        self.assertEqual(self.leitor.ler_entradas_discretas(1, 5, 1), [False])
        self.assertEqual(self.leitor.ler_registradores_entrada(1, 2, 1), [0])

    def test_ignora_outros_enderecos(self):
        for endereco in (2, 3, 4, 5, 247):
            with self.subTest(endereco=endereco):
                self.assertIsNone(self.leitor.ler_entradas_discretas(endereco, 0, 6))
                self.assertIsNone(self.leitor.ler_registradores_entrada(endereco, 0, 4))
        self.assertTrue(ler_maquina(self.leitor, 1).ok)

    def test_rejeita_faixas_fora_do_mapa_e_escrita(self):
        cliente = self.leitor._cliente
        for ler, ultimo in ((cliente.read_discrete_inputs, 5), (cliente.read_input_registers, 3)):
            for inicio, quantidade in ((ultimo + 1, 1), (ultimo, 2)):
                with self.subTest(funcao=ler.__name__, inicio=inicio, quantidade=quantidade):
                    resposta = ler(inicio, count=quantidade, device_id=1)
                    self.assertTrue(resposta.isError())
                    self.assertEqual(resposta.exception_code, 2)
        resposta = cliente.write_register(0, 1, device_id=1)
        self.assertTrue(resposta.isError())
        self.assertEqual(resposta.exception_code, 1)
        self.assertTrue(ler_maquina(self.leitor, 1).ok)

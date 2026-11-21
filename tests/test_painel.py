"""Testes do Painel das Máquinas: comandos, troca de endereço Modbus e a API web do simulador."""

import unittest

from fastapi.testclient import TestClient

import mapa
from coletor.banco import Banco
from coletor.coleta import Coletor
from coletor.estados import Estado
from simulador import controle, painel
from simulador.escravos import filtro_barramento, quem_responde
from simulador.modelo import SEM_EVENTOS, Linha
from simulador.painel import criar_painel
from tests.test_coletor import T0, LeitorSimulado, avancar


def quadro(endereco: int) -> bytes:
    return bytes([endereco, 0x02, 0x01, 0x00, 0x00, 0x00])  # só o 1º byte importa para o filtro


class TestEndereco(unittest.TestCase):
    def setUp(self):
        self.linha = Linha("base", eventos=SEM_EVENTOS, seed=1)
        self.m3 = controle.maquina(self.linha, 3)

    def test_maquina_responde_no_endereco_novo_e_some_do_antigo(self):
        controle.endereco(self.linha, self.m3, 9)
        self.assertEqual(quem_responde(self.linha, 9), 2)
        self.assertIsNone(quem_responde(self.linha, 3))
        self.assertEqual(filtro_barramento(self.linha, True, quadro(3)), b"")  # mestre leva timeout
        self.assertEqual(filtro_barramento(self.linha, True, quadro(9)), quadro(9))

    def test_conflito_cala_as_duas(self):
        controle.endereco(self.linha, self.m3, 4)
        self.assertIsNone(quem_responde(self.linha, 4))
        self.assertIn("CONFLITO com M4", self.linha.log[-1])
        estado = controle.estado(self.linha)
        self.assertEqual(estado["maquinas"][2]["conflito_com"], [4])
        self.assertEqual(estado["maquinas"][3]["conflito_com"], [3])

    def test_cabo_desconectado_nao_responde(self):
        controle.cabo(self.linha, self.m3, False)
        self.assertIsNone(quem_responde(self.linha, 3))
        controle.cabo(self.linha, self.m3, True)
        self.assertEqual(quem_responde(self.linha, 3), 2)

    def test_faixa_de_endereco(self):
        for invalido in (0, 248):
            with self.assertRaises(controle.ErroComando):
                controle.endereco(self.linha, self.m3, invalido)

    def test_supervisorio_perde_a_maquina_e_recupera(self):
        """Ponta a ponta com o coletor: endereço errado vira 'sem comunicação'; voltar ao padrão recupera."""
        linha = Linha("base", eventos=SEM_EVENTOS, seed=2)
        banco = Banco()
        banco.registrar_maquinas(mapa.NOMES)
        coletor = Coletor(LeitorSimulado(linha), banco)
        ts = avancar(linha, coletor, 20, T0)
        m3 = controle.maquina(linha, 3)

        controle.endereco(linha, m3, 30)
        ts = avancar(linha, coletor, 5, ts + 1)
        self.assertEqual(banco.leituras_atuais()[2]["estado"], Estado.SEM_COMUNICACAO.name)

        controle.endereco(linha, m3, 3)
        avancar(linha, coletor, 2, ts + 1)
        self.assertNotEqual(banco.leituras_atuais()[2]["estado"], Estado.SEM_COMUNICACAO.name)


class TestComandos(unittest.TestCase):
    def setUp(self):
        self.linha = Linha("base", eventos=SEM_EVENTOS, seed=1)
        self.m = controle.maquina(self.linha, 2)

    def test_emergencia_trava_ate_rearmar(self):
        controle.emergencia(self.linha, self.m, True)
        for _ in range(10_000):  # ~17 min simulados: não solta sozinha
            self.linha.passo()
        self.assertTrue(self.m.emergencia)
        controle.emergencia(self.linha, self.m, False)
        self.assertFalse(self.m.emergencia)

    def test_falha_com_codigo_e_reparo(self):
        controle.falha(self.linha, self.m, 4)
        self.assertEqual((self.m.falha, self.m.codigo_falha), (True, 4))
        controle.reparar(self.linha, self.m)
        self.assertEqual((self.m.falha, self.m.codigo_falha), (False, 0))
        with self.assertRaises(controle.ErroComando):
            controle.falha(self.linha, self.m, 99)

    def test_comandos_idempotentes_nao_poluem_o_log(self):
        controle.ligar(self.linha, self.m, True)  # já estava ligada
        self.assertEqual(self.linha.log, [])

    def test_trocar_cenario_ao_vivo(self):
        controle.cenario(self.linha, "melhoria")
        self.assertEqual(self.linha.cenario, "melhoria")
        self.assertEqual(self.m.p.ciclo_s, 5.0)


class TestApiPainel(unittest.TestCase):
    def setUp(self):
        self.linha = Linha("base", eventos=SEM_EVENTOS, seed=1)
        self.cliente = TestClient(criar_painel(self.linha, {"velocidade": 1}))

    def test_estado(self):
        e = self.cliente.get("/api/estado").json()
        self.assertEqual([m["endereco_modbus"] for m in e["maquinas"]], [1, 2, 3, 4, 5])
        self.assertEqual(len(e["maquinas"][0]["entradas"]), 6)

    def test_comandos_pela_api(self):
        c = self.cliente
        self.assertTrue(c.post("/api/maquinas/2/emergencia", json={"valor": True}).json()["maquinas"][1]["emergencia"])
        self.assertEqual(c.post("/api/maquinas/2/falha", json={"valor": 2}).json()["maquinas"][1]["codigo_falha"], 2)
        self.assertFalse(c.post("/api/maquinas/2/reparar").json()["maquinas"][1]["falha"])
        self.assertFalse(c.post("/api/maquinas/2/ligada", json={"valor": False}).json()["maquinas"][1]["ligada"])
        self.assertFalse(c.post("/api/maquinas/2/cabo", json={"valor": False}).json()["maquinas"][1]["cabo_conectado"])
        self.assertEqual(c.post("/api/maquinas/2/endereco", json={"valor": 12}).json()["maquinas"][1]["endereco_modbus"], 12)
        self.assertEqual(c.post("/api/cenario", json={"valor": "melhoria"}).json()["cenario"], "melhoria")

    def test_erros(self):
        c = self.cliente
        self.assertEqual(c.post("/api/maquinas/9/emergencia", json={"valor": True}).status_code, 404)
        r = c.post("/api/maquinas/2/endereco", json={"valor": 0})
        self.assertEqual(r.status_code, 422)
        self.assertIn("1 a 247", r.json()["detail"])
        self.assertEqual(c.post("/api/cenario", json={"valor": "xyz"}).status_code, 422)

    def test_pagina_e_fontes(self):
        self.assertIn("PAINEL DAS MÁQUINAS", self.cliente.get("/").text)
        self.assertEqual(self.cliente.get("/fontes/fira-sans-400.woff2").status_code, 200)

    def test_sem_pin_nao_pede_pin(self):
        self.assertFalse(self.cliente.get("/api/estado").json()["pin_exigido"])
        self.assertEqual(self.cliente.post("/api/pin").status_code, 200)


class TestPin(unittest.TestCase):
    """Painel aberto para a rede (simulador com --pin): ver é livre, comandar exige o PIN."""

    def setUp(self):
        self.agora = 1000.0
        self.linha = Linha("base", eventos=SEM_EVENTOS, seed=1)
        self.cliente = TestClient(criar_painel(self.linha, pin="4821", relogio=lambda: self.agora))

    def emergencia(self, pin=None):
        return self.cliente.post("/api/maquinas/2/emergencia", json={"valor": True},
                                 headers={"X-PIN": pin} if pin is not None else {})

    def test_ver_estado_nao_exige_pin(self):
        r = self.cliente.get("/api/estado")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["pin_exigido"])

    def test_comando_sem_pin_ou_errado_nao_age(self):
        self.assertEqual(self.emergencia().status_code, 401)
        self.assertEqual(self.emergencia("0000").status_code, 401)
        self.assertFalse(self.linha.maquinas[1].emergencia)

    def test_pin_certo_age(self):
        self.assertEqual(self.cliente.post("/api/pin", headers={"X-PIN": "4821"}).status_code, 200)
        self.assertEqual(self.emergencia("4821").status_code, 200)
        self.assertTrue(self.linha.maquinas[1].emergencia)

    def test_todos_os_comandos_protegidos(self):
        rotas = [r.path for r in self.cliente.app.routes if "POST" in getattr(r, "methods", set())]
        self.assertGreaterEqual(len(rotas), 8)
        for caminho in rotas:
            caminho = caminho.replace("{numero}", "2")
            self.assertEqual(self.cliente.post(caminho, json={"valor": 1}).status_code, 401, caminho)

    def test_bloqueia_apos_tentativas_erradas(self):
        for _ in range(painel.MAX_TENTATIVAS - 1):
            self.assertEqual(self.emergencia("1111").status_code, 401)
        self.assertEqual(self.emergencia("1111").status_code, 429)
        self.assertEqual(self.emergencia("4821").status_code, 429)  # nem o certo passa durante o bloqueio
        self.agora += painel.BLOQUEIO_S + 1
        self.assertEqual(self.emergencia("4821").status_code, 200)

    def test_acerto_zera_as_tentativas(self):
        for _ in range(painel.MAX_TENTATIVAS - 1):
            self.emergencia("1111")
        self.emergencia("4821")
        self.assertEqual(self.emergencia("1111").status_code, 401)  # recomeçou a contagem

    def test_formato_do_pin(self):
        for valido in ("1234", "12345678"):
            self.assertTrue(painel.pin_valido(valido))
        for invalido in ("123", "123456789", "12a4", ""):
            self.assertFalse(painel.pin_valido(invalido))


if __name__ == "__main__":
    unittest.main()

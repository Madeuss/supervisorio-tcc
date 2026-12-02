"""Testes da API do dashboard, com um banco montado a partir do modelo da linha."""

import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import mapa
from api.app import criar_app
from coletor.banco import Banco
from coletor.coleta import Coletor
from simulador.modelo import SEM_EVENTOS, Linha
from tests.test_coletor import LeitorSimulado, avancar


class TestApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp())
        cls.caminho = cls.pasta / "teste.db"
        linha = Linha("melhoria", eventos=SEM_EVENTOS, seed=7)
        banco = Banco(cls.caminho)
        banco.registrar_maquinas(mapa.NOMES)
        cls.duracao = 3600
        cls.t0 = time.time() - cls.duracao  # termina "agora", para o dado contar como atual
        cls.fim = avancar(linha, Coletor(LeitorSimulado(linha), banco), cls.duracao, cls.t0)
        banco.fechar()
        cls.cliente = TestClient(criar_app(cls.caminho))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.pasta, ignore_errors=True)

    def periodo(self):
        return {"inicio": self.t0, "fim": self.fim}

    def test_config_tem_categoria_de_cor_para_todo_estado(self):
        c = self.cliente.get("/api/config").json()
        self.assertEqual(len(c["maquinas"]), 5)
        categorias = {e["id"]: e["categoria"] for e in c["estados"]}
        self.assertEqual(categorias["PRODUZINDO"], "funcionando")
        self.assertEqual(categorias["FALHA"], "parada")
        self.assertEqual(categorias["AGUARDANDO"], "alerta")
        self.assertEqual(categorias["SEM_COMUNICACAO"], "desconhecido")

    def test_atual(self):
        with patch("api.app.time.time", return_value=self.fim + 1):
            a = self.cliente.get("/api/atual").json()
        self.assertTrue(a["coletor_ativo"])
        self.assertEqual([m["endereco"] for m in a["maquinas"]], list(mapa.ENDERECOS))
        self.assertTrue(all(m["estado"] and m["desde"] and len(m["entradas"]) == 6 for m in a["maquinas"]))

    def test_resumo_aponta_gargalo_com_evidencias(self):
        r = self.cliente.get("/api/resumo", params=self.periodo()).json()
        g = r["gargalo"]
        self.assertEqual((g["endereco"], g["confirmado"]), (4, True))
        self.assertEqual([e["posicao"] for e in g["evidencias"]], ["antes"] * 3 + ["depois"])
        self.assertGreater(r["linha"]["pecas_boas"], 0)
        self.assertAlmostEqual(sum(r["maquinas"][0]["pct"].values()), 100, places=6)

    def test_linha_do_tempo_agrega_e_cobre_o_periodo(self):
        t = self.cliente.get("/api/linha-do-tempo", params={**self.periodo(), "segmentos": 100}).json()
        for m, trechos in t["maquinas"].items():
            self.assertLessEqual(len(trechos), 100, f"M{m}")
            coberto = sum(b - a for a, b, *_ in trechos)
            self.assertAlmostEqual(coberto, self.fim - self.t0, delta=40, msg=f"M{m}")

    def test_ocorrencias(self):
        o = self.cliente.get("/api/ocorrencias", params=self.periodo()).json()["ocorrencias"]
        self.assertTrue(any(x["estado"] == "FALHA" and x["codigo_falha"] for x in o))

    def test_periodo_invalido(self):
        self.assertEqual(self.cliente.get("/api/resumo", params={"inicio": 10, "fim": 5}).status_code, 422)

    def test_api_nao_escreve_no_banco(self):
        antes = self.caminho.stat().st_mtime_ns
        for rota in ("/api/atual", "/api/resumo", "/api/linha-do-tempo", "/api/ocorrencias"):
            self.cliente.get(rota)
        self.assertEqual(self.caminho.stat().st_mtime_ns, antes)

    def test_paginas_e_fontes(self):
        self.assertIn("Linha ao vivo", self.cliente.get("/").text)
        self.assertIn("Histórico", self.cliente.get("/historico").text)
        self.assertEqual(self.cliente.get("/fontes/fira-sans-400.woff2").headers["content-type"], "font/woff2")


class TestApiSemBanco(unittest.TestCase):
    def test_503_quando_o_coletor_nunca_rodou(self):
        cliente = TestClient(criar_app(Path(tempfile.gettempdir()) / "nao-existe-supervisorio.db"))
        self.assertEqual(cliente.get("/api/atual").status_code, 503)
        self.assertEqual(cliente.get("/api/config").status_code, 200)  # a tela ainda monta


if __name__ == "__main__":
    unittest.main()

"""API HTTP do supervisório (somente leitura do banco) e servidor do dashboard.

Nada aqui escreve no banco nem fala com o barramento: o dashboard só consulta o que o
coletor gravou. Os tempos vão e voltam em segundos Unix; `agora` é sempre o relógio do
servidor, para que telas com relógio errado ainda saibam se o dado está velho.
"""

from __future__ import annotations

import mimetypes
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import mapa
from coletor.banco import Banco
from coletor.estados import CATEGORIA, Estado
from coletor.gargalo import calcular_indicadores, detectar_gargalo

WEB = Path(__file__).resolve().parent.parent / "web"
DADO_VELHO_S = 5.0  # sem leitura nova há mais que isso: o coletor parou
JANELA_PADRAO_S = 15 * 60
MAX_PERIODO_S = 31 * 24 * 3600

mimetypes.add_type("font/woff2", ".woff2")  # o Windows não registra esse tipo
mimetypes.add_type("text/javascript", ".js")


def criar_app(caminho_banco: str | Path) -> FastAPI:
    app = FastAPI(title="Supervisório da linha", docs_url="/api/docs", redoc_url=None)

    @contextmanager
    def banco():
        try:
            b = Banco(caminho_banco, somente_leitura=True)
        except FileNotFoundError:
            raise HTTPException(503, "Banco ainda não existe: o coletor não rodou nenhuma vez.") from None
        try:
            yield b
        finally:
            b.con.close()

    def periodo(inicio: float | None, fim: float | None, janela: float | None) -> tuple[float, float]:
        t1 = fim if fim is not None else time.time()
        t0 = inicio if inicio is not None else t1 - (janela or JANELA_PADRAO_S)
        if not 0 < t1 - t0 <= MAX_PERIODO_S:
            raise HTTPException(422, "Período inválido (precisa de início < fim e no máximo 31 dias).")
        return t0, t1

    @app.get("/api/config")
    def config():
        return {
            "maquinas": [{"endereco": e, "nome": mapa.NOMES[e]} for e in mapa.ENDERECOS],
            "estados": [{"id": e.name, "rotulo": e.value, "categoria": CATEGORIA[e].value} for e in Estado],
            "codigos_falha": {str(k): v for k, v in mapa.CODIGOS_FALHA.items()},
            "dado_velho_s": DADO_VELHO_S,
            "janela_padrao_s": JANELA_PADRAO_S,
        }

    @app.get("/api/atual")
    def atual():
        agora = time.time()
        with banco() as b:
            nomes = b.nomes()
            desde = b.estado_desde()
            linhas = {r["maquina"]: r for r in b.leituras_atuais()}
        maquinas = []
        for e in mapa.ENDERECOS:
            r = linhas.get(e)
            maquinas.append({
                "endereco": e,
                "nome": nomes.get(e, mapa.NOMES[e]),
                "estado": r["estado"] if r else None,
                "desde": desde.get(e),
                "ts": r["ts"] if r else None,
                "entradas": r["entradas"] if r else None,
                "contador": r["contador"] if r else None,
                "refugo": r["refugo"] if r else None,
                "codigo_falha": r["codigo_falha"] if r else None,
            })
        ultima = max((m["ts"] for m in maquinas if m["ts"]), default=None)
        return {
            "agora": agora,
            "ultima_leitura": ultima,
            "coletor_ativo": ultima is not None and agora - ultima <= DADO_VELHO_S,
            "maquinas": maquinas,
        }

    @app.get("/api/resumo")
    def resumo(inicio: float | None = None, fim: float | None = None,
               janela: float | None = Query(None, gt=0, description="segundos até `fim` (padrão 15 min)")):
        t0, t1 = periodo(inicio, fim, janela)
        with banco() as b:
            nomes = b.nomes()
            ind = calcular_indicadores(b.tempos_por_estado(t0, t1), nomes)
            prod = b.producao(t0, t1)
            cobertura = b.cobertura(t0, t1)
        g = detectar_gargalo(ind)
        ultima = mapa.ENDERECOS[-1]
        boas = prod[ultima][0] - prod[ultima][1]
        refugo = sum(r for _, r in prod.values())
        horas = (cobertura[1] - cobertura[0]) / 3600 if cobertura else 0
        return {
            "inicio": t0,
            "fim": t1,
            "cobertura": cobertura,
            "linha": {
                "pecas_boas": boas,
                "pecas_por_hora": boas / horas if horas > 0 else None,
                "refugo": refugo,
                "refugo_pct": 100 * refugo / (boas + refugo) if boas + refugo else None,
            },
            "maquinas": [{
                "endereco": i.endereco,
                "nome": i.nome,
                "observado_s": i.observado,
                "sem_comunicacao_s": i.segundos.get(Estado.SEM_COMUNICACAO, 0.0),
                "pct": {e.name: i.pct(e) for e in Estado if e is not Estado.SEM_COMUNICACAO},
                "ativo_pct": i.ativo_pct,
                "pecas": prod.get(i.endereco, (0, 0))[0],
                "refugo": prod.get(i.endereco, (0, 0))[1],
            } for i in ind],
            "gargalo": {
                "endereco": g.endereco,
                "ativo_pct": g.ativo_pct,
                "confirmado": g.confirmado,
                "segundo": {"endereco": g.segundo[0], "ativo_pct": g.segundo[1]} if g.segundo else None,
                "evidencias": [{
                    "endereco": ev.endereco, "nome": ev.nome, "posicao": ev.posicao,
                    "bloqueada_pct": ev.bloqueada_pct, "aguardando_pct": ev.aguardando_pct,
                    "confirma": ev.confirma,
                } for ev in g.evidencias],
            },
        }

    @app.get("/api/linha-do-tempo")
    def linha_do_tempo(inicio: float | None = None, fim: float | None = None,
                       janela: float | None = Query(None, gt=0),
                       segmentos: int = Query(600, ge=10, le=2000)):
        t0, t1 = periodo(inicio, fim, janela)
        with banco() as b:
            dados = b.linha_do_tempo(t0, t1, segmentos)
        return {"inicio": t0, "fim": t1,
                "maquinas": {str(m): [list(t) for t in trechos] for m, trechos in dados.items()}}

    @app.get("/api/ocorrencias")
    def ocorrencias(inicio: float | None = None, fim: float | None = None,
                    janela: float | None = Query(None, gt=0)):
        t0, t1 = periodo(inicio, fim, janela)
        with banco() as b:
            linhas = b.ocorrencias(t0, t1)
        return {"inicio": t0, "fim": t1, "ocorrencias": [
            {"maquina": m, "estado": e, "codigo_falha": c, "vezes": n, "segundos": s}
            for m, e, c, n, s in linhas
        ]}

    @app.get("/historico", include_in_schema=False)
    def pagina_historico():
        return FileResponse(WEB / "historico.html")

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app

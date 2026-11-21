"""Sobe a demo inteira: simulador + coletor + dashboard, num comando só.

    python iniciar.py                              # cenário base, tempo real
    python iniciar.py --cenario melhoria --velocidade 5
    python iniciar.py --pin 4821                   # feira: Painel liberado no tablet, com PIN

Supervisório em http://localhost:8000 e Painel das Máquinas em http://localhost:8001 (sem --pin,
o painel só abre neste computador).
O simulador fica neste terminal (os mesmos comandos do painel: f/e/d/c N, a N END; q sai
e encerra tudo). Coletor e supervisório rodam em segundo plano, com log em dados/logs/.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
LOGS = RAIZ / "dados" / "logs"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Sobe simulador, coletor e dashboard.")
    ap.add_argument("--cenario", default="base")
    ap.add_argument("--velocidade", default="1")
    ap.add_argument("--porta-web", default="8000", help="supervisório")
    ap.add_argument("--porta-painel", default="8001", help="Painel das Máquinas")
    ap.add_argument("--banco", default="dados/supervisorio.db")
    ap.add_argument("--pin", help="libera o Painel das Máquinas na rede (tablet) com este PIN; "
                                  "sem ele, o painel só abre neste computador")
    a = ap.parse_args()

    LOGS.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    fundo = []
    try:
        print("Iniciando simulador, coletor e dashboard...\n", flush=True)
        simulador = subprocess.Popen([py, "-m", "simulador", "--cenario", a.cenario,
                                      "--velocidade", a.velocidade, "--status", "0",
                                      "--porta-painel", a.porta_painel,
                                      "--porta-supervisorio", a.porta_web,
                                      *(["--pin", a.pin] if a.pin else [])], cwd=RAIZ)
        time.sleep(1.5)  # o coletor espera a porta, mas assim o log começa limpo
        for nome, args in (("coletor", ["-m", "coletor", "--banco", a.banco, "--resumo", "0"]),
                           ("api", ["-m", "api", "--banco", a.banco, "--porta", a.porta_web])):
            log = open(LOGS / f"{nome}.log", "a", encoding="utf-8")
            # stdin=DEVNULL: no Windows, herdar o teclado que o simulador está lendo trava a
            # partida do processo filho até a próxima linha digitada.
            fundo.append(subprocess.Popen([py, *args], cwd=RAIZ, stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=subprocess.STDOUT))
        print(f"Supervisório: http://localhost:{a.porta_web}   (logs em {LOGS.relative_to(RAIZ)})\n", flush=True)
        simulador.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for p in fundo:
            p.terminate()
        for p in fundo:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()

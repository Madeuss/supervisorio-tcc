"""Sobe a demo inteira: simulador + coletor + dashboard, num comando só.

    python iniciar.py                              # cenário base, tempo real
    python iniciar.py --cenario melhoria --velocidade 5

O simulador fica neste terminal (comandos f/e/d/c N para provocar situações; q sai e
encerra tudo). Coletor e dashboard rodam em segundo plano, com log em dados/logs/.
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
    ap.add_argument("--porta-web", default="8000")
    ap.add_argument("--banco", default="dados/supervisorio.db")
    a = ap.parse_args()

    LOGS.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    fundo = []
    try:
        print("Iniciando simulador, coletor e dashboard...\n", flush=True)
        simulador = subprocess.Popen([py, "-m", "simulador", "--cenario", a.cenario,
                                      "--velocidade", a.velocidade, "--status", "0"], cwd=RAIZ)
        time.sleep(1.5)  # o coletor espera a porta, mas assim o log começa limpo
        for nome, args in (("coletor", ["-m", "coletor", "--banco", a.banco, "--resumo", "0"]),
                           ("api", ["-m", "api", "--banco", a.banco, "--porta", a.porta_web])):
            log = open(LOGS / f"{nome}.log", "a", encoding="utf-8")
            # stdin=DEVNULL: no Windows, herdar o teclado que o simulador está lendo trava a
            # partida do processo filho até a próxima linha digitada.
            fundo.append(subprocess.Popen([py, *args], cwd=RAIZ, stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=subprocess.STDOUT))
        print(f"Dashboard: http://localhost:{a.porta_web}   (logs em {LOGS.relative_to(RAIZ)})\n", flush=True)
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

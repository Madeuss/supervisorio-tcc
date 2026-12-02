"""Sobe a demo inteira: simulador + coletor + dashboard, num comando só.

    python iniciar.py                              # cenário base, tempo real
    python iniciar.py --cenario melhoria --velocidade 5
    python iniciar.py --m1-wokwi                  # M1 no Wokwi, M2 a M5 simuladas
    python iniciar.py --pin 4821                  # Painel na rede, com PIN

Supervisório em http://localhost:8000 e Painel das Máquinas em http://localhost:8001.
Por padrão, o painel só abre neste computador.
O simulador fica neste terminal (os mesmos comandos do painel: f/e/d/c N, a N END; q sai
e encerra tudo). Coletor e supervisório rodam em segundo plano, com log em dados/logs/.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

import mapa

RAIZ = Path(__file__).resolve().parent
LOGS = RAIZ / "dados" / "logs"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Sobe simulador, coletor e dashboard.")
    ap.add_argument("--cenario", default="base")
    ap.add_argument("--velocidade", default="1")
    ap.add_argument("--porta-web", default="8000", help="supervisório")
    ap.add_argument("--porta-painel", default="8001", help="Painel das Máquinas")
    origem_m1 = ap.add_mutually_exclusive_group()
    origem_m1.add_argument("--m1-wokwi", action="store_true", help="usa a M1 do Wokwi na linha")
    origem_m1.add_argument("--porta-m1", help="porta da M1 externa, por exemplo COM5 ou /dev/ttyUSB0")
    ap.add_argument("--banco", help="arquivo SQLite para o histórico da linha")
    ap.add_argument("--pin", help="libera o Painel das Máquinas na rede (tablet) com este PIN; "
                                  "sem ele, o painel só abre neste computador")
    a = ap.parse_args()

    porta_m1 = a.porta_m1
    banco_padrao = "dados/supervisorio.db"
    if a.m1_wokwi:
        porta_m1 = mapa.PORTA_M1_WOKWI
        banco_padrao = "dados/supervisorio-wokwi.db"
    elif porta_m1:
        banco_padrao = "dados/supervisorio-m1.db"
    if porta_m1 == mapa.PORTA_PADRAO:
        ap.error("--porta-m1 deve ser diferente da porta do simulador")

    banco = a.banco or banco_padrao
    args_simulador = ["-m", "simulador", "--cenario", a.cenario, "--velocidade", a.velocidade,
                      "--status", "0", "--porta-painel", a.porta_painel, "--porta-supervisorio", a.porta_web]
    args_coletor = ["-m", "coletor", "--banco", banco, "--resumo", "0"]
    if porta_m1:
        args_simulador += ["--banco-m1", banco]
        args_coletor += ["--porta-m1", porta_m1]
    if a.pin is not None:
        args_simulador += ["--pin", a.pin]

    LOGS.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    processos = []
    try:
        print("Iniciando simulador, coletor e dashboard...\n", flush=True)
        simulador = subprocess.Popen([py, *args_simulador], cwd=RAIZ)
        processos.append(simulador)
        time.sleep(1.5)  # o coletor espera a porta, mas assim o log começa limpo
        for nome, args in (("coletor", args_coletor),
                           ("api", ["-m", "api", "--banco", banco, "--porta", a.porta_web])):
            # stdin=DEVNULL: no Windows, herdar o teclado que o simulador está lendo trava a
            # partida do processo filho até a próxima linha digitada.
            with open(LOGS / f"{nome}.log", "a", encoding="utf-8") as log:
                processos.append(subprocess.Popen([py, *args], cwd=RAIZ, stdin=subprocess.DEVNULL,
                                                  stdout=log, stderr=subprocess.STDOUT))
        print(f"Supervisório: http://localhost:{a.porta_web}   (logs em {LOGS.relative_to(RAIZ)})\n", flush=True)
        simulador.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for p in processos:
            if p.poll() is None:
                p.terminate()
        for p in processos:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()

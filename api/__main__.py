"""Servidor do dashboard.

    python -m api                          # http://0.0.0.0:8000 (abre de qualquer tela da rede)
    python -m api --porta 8080 --banco dados/supervisorio.db
"""

import argparse
import socket
import sys

import uvicorn

from api.app import criar_app


def ip_na_rede() -> str:
    """IP desta máquina na rede local (para mostrar o endereço que as outras telas devem abrir)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))  # não envia nada; só escolhe a interface de saída
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="API + dashboard do supervisório.")
    ap.add_argument("--banco", default="dados/supervisorio.db")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = aceita outras telas da rede")
    ap.add_argument("--porta", type=int, default=8000)
    a = ap.parse_args()
    print(f"Dashboard: http://localhost:{a.porta}  (outras telas da rede: http://{ip_na_rede()}:{a.porta})",
          flush=True)
    uvicorn.run(criar_app(a.banco), host=a.host, port=a.porta, log_level="warning")


if __name__ == "__main__":
    main()

"""Mapa de registradores Modbus das máquinas da linha.

Fonte única da verdade, compartilhada pelo simulador (escravo) e pelo coletor (mestre).
Igual para todas as máquinas, endereços 1 a 5.

PROPOSTA, ainda a validar com o grupo.
"""

# Endereços Modbus dos escravos, na ordem da linha.
ENDERECOS = (1, 2, 3, 4, 5)

# Nomes provisórios (o ramo da fábrica fictícia ainda não foi escolhido).
NOMES = {
    1: "Alimentação",
    2: "Processamento",
    3: "Montagem",
    4: "Inspeção",
    5: "Embalagem",
}

# --- Entradas discretas (FC02) ----------------------------------------------------
DI_LIGADA = 0
DI_EMERGENCIA = 1
DI_FALHA = 2
DI_EM_CICLO = 3
DI_PECA_ENTRADA = 4
DI_SAIDA_OCUPADA = 5
N_ENTRADAS_DISCRETAS = 6

# --- Registradores de entrada (FC04) ----------------------------------------------
IR_CONTADOR_ALTO = 0  # contador de peças, 32 bits: palavra alta primeiro (big-endian)
IR_CONTADOR_BAIXO = 1
IR_REFUGO = 2
IR_CODIGO_FALHA = 3
N_REGISTRADORES_ENTRADA = 4

CODIGOS_FALHA = {
    0: "Sem falha",
    1: "Sobrecarga do motor",
    2: "Falha de sensor",
    3: "Atolamento de peça",
    4: "Falta de ar comprimido",
}

# --- Comunicação --------------------------------------------------------------------
# Padrão de desenvolvimento: quadros RTU sobre TCP local (sem driver de porta virtual).
# Com com0com ou hardware real, basta trocar por "COM5", "/dev/ttyUSB0" etc.
PORTA_PADRAO = "socket://127.0.0.1:5020"
PORTA_M1_WOKWI = "rfc2217://127.0.0.1:4000"
BAUDRATE = 19200
PARIDADE = "N"
BITS_DADOS = 8
BITS_PARADA = 1

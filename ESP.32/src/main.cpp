#include <Arduino.h>
#include <ModbusRTU.h>

namespace {
constexpr uint8_t ENDERECO_M1 = 1;
constexpr unsigned long BAUDRATE = 19200;
constexpr unsigned long DEBOUNCE_MS = 15;
constexpr unsigned long TEMPO_ATOLAMENTO_MS = 5000;
constexpr int PIN_MOTOR = 23;
constexpr int PIN_ALARME = 26;

// Endereços Modbus de mapa.py, com base zero.
constexpr uint16_t DI_LIGADA = 0;
constexpr uint16_t DI_FALHA = 2;
constexpr uint16_t DI_EM_CICLO = 3;
constexpr uint16_t DI_PECA_ENTRADA = 4;
constexpr uint16_t N_ENTRADAS = 6;
constexpr uint16_t IR_CONTADOR_ALTO = 0;
constexpr uint16_t IR_CONTADOR_BAIXO = 1;
constexpr uint16_t IR_CODIGO_FALHA = 3;
constexpr uint16_t N_REGISTRADORES = 4;

enum class Falha : uint16_t { NENHUMA = 0, SOBRECARGA = 1, SENSOR = 2, ATOLAMENTO = 3 };

class Entrada {
public:
  explicit Entrada(int pino) : pino(pino) {}

  void iniciar() const { pinMode(pino, INPUT_PULLUP); }

  bool ler(unsigned long agora) {
    const bool bruto = digitalRead(pino) == LOW;
    if (bruto != brutoAnterior) {
      brutoAnterior = bruto;
      mudouEm = agora;
    }
    if (agora - mudouEm >= DEBOUNCE_MS) {
      ativo = bruto;
    }
    return ativo;
  }

private:
  const int pino;
  bool ativo = false;
  bool brutoAnterior = false;
  unsigned long mudouEm = 0;
};

Entrada botaoStart(21);
Entrada botaoStop(22);
Entrada sensorS1(18);
Entrada sensorS2(19);
Entrada chaveSobrecarga(32);
Entrada chaveFalhaSensor(33);
Entrada botaoRearme(25);
ModbusRTU modbus;

bool motorLigado = false;
bool atolada = false;
Falha falhaTravada = Falha::NENHUMA;
bool startAnterior = false;
bool s2Anterior = false;
bool rearmeAnterior = false;
uint32_t contador = 0;
unsigned long inicioBloqueio = 0;

void publicarEstado(bool s1, Falha falha) {
  modbus.Ists(DI_LIGADA, motorLigado);
  modbus.Ists(DI_FALHA, falha != Falha::NENHUMA);
  modbus.Ists(DI_EM_CICLO, motorLigado);
  modbus.Ists(DI_PECA_ENTRADA, s1);
  modbus.Ireg(IR_CONTADOR_ALTO, static_cast<uint16_t>(contador >> 16));
  modbus.Ireg(IR_CONTADOR_BAIXO, static_cast<uint16_t>(contador));
  modbus.Ireg(IR_CODIGO_FALHA, static_cast<uint16_t>(falha));
}
}  // namespace

void setup() {
  botaoStart.iniciar();
  botaoStop.iniciar();
  sensorS1.iniciar();
  sensorS2.iniciar();
  chaveSobrecarga.iniciar();
  chaveFalhaSensor.iniciar();
  botaoRearme.iniciar();
  pinMode(PIN_MOTOR, OUTPUT);
  pinMode(PIN_ALARME, OUTPUT);
  digitalWrite(PIN_MOTOR, LOW);
  digitalWrite(PIN_ALARME, LOW);

  // UART0 é a serial encaminhada pelo Wokwi e carrega apenas quadros RTU.
  Serial.begin(BAUDRATE, SERIAL_8N1);
  modbus.begin(&Serial);
  modbus.server(ENDERECO_M1);
  modbus.addIsts(0, false, N_ENTRADAS);
  modbus.addIreg(0, 0, N_REGISTRADORES);
  modbus.onRequest([](Modbus::FunctionCode funcao, Modbus::RequestData pedido) {
    const bool discretas = funcao == Modbus::FC_READ_INPUT_STAT;
    if (!discretas && funcao != Modbus::FC_READ_INPUT_REGS) {
      return Modbus::EX_ILLEGAL_FUNCTION;
    }
    if (pedido.regCount == 0 || pedido.regCount > (discretas ? 2000 : 125)) {
      return Modbus::EX_ILLEGAL_VALUE;
    }
    const uint32_t fim = static_cast<uint32_t>(pedido.reg.address) + pedido.regCount;
    if (fim > (discretas ? N_ENTRADAS : N_REGISTRADORES)) {
      return Modbus::EX_ILLEGAL_ADDRESS;
    }
    return Modbus::EX_SUCCESS;
  });
}

void loop() {
  const unsigned long agora = millis();
  const bool start = botaoStart.ler(agora);
  const bool stop = botaoStop.ler(agora);
  const bool s1 = sensorS1.ler(agora);
  const bool s2 = sensorS2.ler(agora);
  const bool sobrecarga = chaveSobrecarga.ler(agora);
  const bool falhaSensor = chaveFalhaSensor.ler(agora);
  const bool rearme = botaoRearme.ler(agora);

  if (!s1) {
    atolada = false;
  }
  if (falhaTravada == Falha::NENHUMA) {
    if (sobrecarga) {
      falhaTravada = Falha::SOBRECARGA;
    } else if (falhaSensor) {
      falhaTravada = Falha::SENSOR;
    }
  } else if (rearme && !rearmeAnterior && !sobrecarga && !falhaSensor && !atolada) {
    falhaTravada = Falha::NENHUMA;
  }

  if (stop || atolada || falhaTravada != Falha::NENHUMA) {
    motorLigado = false;
  } else if (start && !startAnterior && !rearme) {
    motorLigado = true;
  }
  if (!motorLigado || !s1) {
    inicioBloqueio = agora;
  } else if (agora - inicioBloqueio >= TEMPO_ATOLAMENTO_MS) {
    motorLigado = false;
    atolada = true;
  }
  if (motorLigado && s2 && !s2Anterior) {
    ++contador;
  }
  startAnterior = start;
  s2Anterior = s2;
  rearmeAnterior = rearme;

  Falha falha = falhaTravada;
  if (falha == Falha::NENHUMA && atolada) {
    falha = Falha::ATOLAMENTO;
  }
  digitalWrite(PIN_MOTOR, motorLigado ? HIGH : LOW);
  digitalWrite(PIN_ALARME, falha != Falha::NENHUMA ? HIGH : LOW);
  publicarEstado(s1, falha);
  modbus.task();
  delay(1);
}

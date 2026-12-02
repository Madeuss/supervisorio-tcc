// Protótipo inicial. O PlatformIO compila o firmware Modbus em src/main.cpp.
#include <Arduino.h>

const int PIN_START = 21;
const int PIN_STOP = 22;
const int PIN_S1 = 18;
const int PIN_S2 = 19;
const int PIN_MOTOR = 23;
const int PIN_ALARME = 26;

bool motorLigado = false;
bool startAnterior = false;
bool s2Anterior = false;
bool bloqueado = false;
bool alarme = false;

uint32_t contador = 0;
unsigned long inicioBloqueio = 0;

void setup() {
  Serial.begin(115200);

  pinMode(PIN_START, INPUT_PULLUP);
  pinMode(PIN_STOP, INPUT_PULLUP);
  pinMode(PIN_S1, INPUT_PULLUP);
  pinMode(PIN_S2, INPUT_PULLUP);

  pinMode(PIN_MOTOR, OUTPUT);
  pinMode(PIN_ALARME, OUTPUT);

  Serial.println("TCC 2026 - Esteira M1 iniciada");
}

void loop() {
  bool start = digitalRead(PIN_START) == LOW;
  bool stop = digitalRead(PIN_STOP) == LOW;
  bool s1 = digitalRead(PIN_S1) == LOW;
  bool s2 = digitalRead(PIN_S2) == LOW;

  // Detecta congestionamento
  if (motorLigado && s1) {
    if (inicioBloqueio == 0) {
      inicioBloqueio = millis();
    } else if (millis() - inicioBloqueio >= 5000) {
      motorLigado = false;
      bloqueado = true;
      alarme = true;

      Serial.println("ALARME: Congestionamento!");
    }
  }

  // Libera o bloqueio quando S1 desaciona
  if (!s1) {
    inicioBloqueio = 0;
    bloqueado = false;
    alarme = false;
  }

  // Controle START / STOP
  if (stop) {
    motorLigado = false;
  } else if (start && !startAnterior && !bloqueado) {
    motorLigado = true;
  }

  startAnterior = start;

  // Contagem de peças pelo S2
  if (motorLigado && s2 && !s2Anterior) {
    contador++;

    Serial.print("Peca produzida! Total = ");
    Serial.println(contador);
  }

  s2Anterior = s2;

  // Sinalização
  digitalWrite(PIN_MOTOR, motorLigado ? HIGH : LOW);
  digitalWrite(PIN_ALARME, alarme ? HIGH : LOW);

  delay(10);
}

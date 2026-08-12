#include <Arduino.h>

#include "config.h"
#include "xband_core.h"

#if !XBAND_SIMULATION
#include <ESP32Servo.h>
#include <MFRC522.h>
#include <Preferences.h>
#include <SPI.h>
#endif

namespace {

using xband::BandRecord;
using xband::BandStatus;
using xband::ReturnController;
using xband::ReturnResult;

BandRecord gBands[] = {
    {"BAND-001", "04A1B2C3", "W001", BandStatus::kCheckedOut},
    {"BAND-002", "04332211", "W002", BandStatus::kCheckedOut},
    {"BAND-003", "04112233", "W001", BandStatus::kReturned},
};

constexpr std::size_t kBandCount = sizeof(gBands) / sizeof(gBands[0]);
ReturnController gController(gBands, kBandCount,
                             xband::config::kInsertionTimeoutMs);

const char* kWorkers[] = {"W001", "W002"};
constexpr std::size_t kWorkerCount = sizeof(kWorkers) / sizeof(kWorkers[0]);
int gSelectedWorkerIndex = -1;
std::uint32_t gSimulationTimeOffsetMs = 0;

#if !XBAND_SIMULATION
MFRC522 gRfid(xband::config::kRfidSsPin, xband::config::kRfidRstPin);
Servo gGateServo;
Preferences gPreferences;
bool gLastIrActive = false;
#endif

std::uint32_t currentTimeMs() {
  return millis() + gSimulationTimeOffsetMs;
}

void setIndicators(bool success, bool error) {
  digitalWrite(xband::config::kGreenLedPin, success ? HIGH : LOW);
  digitalWrite(xband::config::kRedLedPin, error ? HIGH : LOW);
}

void beepOnce() {
  digitalWrite(xband::config::kBuzzerPin, HIGH);
  delay(70);
  digitalWrite(xband::config::kBuzzerPin, LOW);
}

void setGateOpen(bool open) {
#if XBAND_SIMULATION
  Serial.printf("[GATE] %s\n", open ? "OPEN" : "CLOSED");
#else
  gGateServo.write(open ? xband::config::kGateOpenAngle
                        : xband::config::kGateClosedAngle);
#endif
}

void printResult(ReturnResult result) {
  if (result == ReturnResult::kNone) {
    return;
  }
  Serial.printf("[RESULT] %s\n", xband::toString(result));

  switch (result) {
    case ReturnResult::kAccepted:
      setGateOpen(true);
      setIndicators(false, false);
      break;
    case ReturnResult::kSuccess:
      setGateOpen(false);
      setIndicators(true, false);
      beepOnce();
      break;
    case ReturnResult::kTimeout:
    case ReturnResult::kUnknownBand:
    case ReturnResult::kWrongWorker:
    case ReturnResult::kDuplicate:
    case ReturnResult::kNoWorker:
      setGateOpen(false);
      setIndicators(false, true);
      beepOnce();
      break;
    default:
      break;
  }
}

String normalizeUid(String uid) {
  uid.trim();
  uid.replace(":", "");
  uid.replace(" ", "");
  uid.toUpperCase();
  return uid;
}

void handleWorker(const String& workerId) {
  const String normalized = normalizeUid(workerId);
  if (normalized == "NONE" || normalized == "LOGOUT") {
    printResult(gController.logoutWorker());
    gSelectedWorkerIndex = -1;
    return;
  }

  for (std::size_t i = 0; i < kWorkerCount; ++i) {
    if (normalized.equalsIgnoreCase(kWorkers[i])) {
      const ReturnResult result = gController.selectWorker(kWorkers[i]);
      printResult(result);
      if (result == ReturnResult::kWorkerSelected) {
        gSelectedWorkerIndex = static_cast<int>(i);
        setIndicators(false, false);
      }
      return;
    }
  }
  Serial.printf("[ERROR] Unknown worker: %s\n", normalized.c_str());
}

void handleTag(const String& rawUid) {
  const String uid = normalizeUid(rawUid);
  const ReturnResult result = gController.scanBand(uid.c_str(), currentTimeMs());
  printResult(result);
  if (result == ReturnResult::kAccepted) {
    const BandRecord* band = gController.pendingBand();
    Serial.printf("[BAND] %s accepted. Insert within %lu ms.\n", band->bandId,
                  static_cast<unsigned long>(xband::config::kInsertionTimeoutMs));
  }
}

void handleInsertion() {
  const BandRecord* pendingBand = gController.pendingBand();
  const ReturnResult result = gController.confirmInsertion(currentTimeMs());
#if !XBAND_SIMULATION
  if (result == ReturnResult::kSuccess && pendingBand != nullptr) {
    gPreferences.putUChar(
        pendingBand->bandId,
        static_cast<std::uint8_t>(pendingBand->status));
  }
#endif
  printResult(result);
}

void printStatus() {
  Serial.printf("[STATUS] worker=%s pending=%s mode=%s time=%lu\n",
                gController.activeWorkerId() == nullptr
                    ? "NONE"
                    : gController.activeWorkerId(),
                gController.pendingBand() == nullptr
                    ? "NONE"
                    : gController.pendingBand()->bandId,
                XBAND_SIMULATION ? "SIMULATION" : "HARDWARE",
                static_cast<unsigned long>(currentTimeMs()));
  for (std::size_t i = 0; i < kBandCount; ++i) {
    Serial.printf("  %s uid=%s worker=%s status=%s\n", gBands[i].bandId,
                  gBands[i].uid, gBands[i].assignedWorkerId,
                  xband::toString(gBands[i].status));
  }
}

#if XBAND_SIMULATION
void resetDemoData() {
  gController.cancelPending();
  gController.logoutWorker();
  gBands[0].status = BandStatus::kCheckedOut;
  gBands[1].status = BandStatus::kCheckedOut;
  gBands[2].status = BandStatus::kReturned;
  gSelectedWorkerIndex = -1;
  gSimulationTimeOffsetMs = 0;
  setGateOpen(false);
  setIndicators(false, false);
  Serial.println("[RESET] Demo data restored.");
}
#endif

void printHelp() {
  Serial.println("\nX-band return PoC commands:");
#if XBAND_SIMULATION
  Serial.println("  worker W001       select worker W001");
  Serial.println("  worker W002       select worker W002");
  Serial.println("  logout            clear current worker");
  Serial.println("  tag 04A1B2C3      scan a band UID");
  Serial.println("  insert             simulate IR insertion event");
  Serial.println("  advance 6000       advance simulation time in ms");
  Serial.println("  cancel             cancel pending return");
  Serial.println("  status             print workers and bands");
  Serial.println("  reset              restore demo data");
#else
  Serial.println("  logout             clear current worker");
  Serial.println("  status             print device status");
  Serial.println("  simulation commands are disabled in hardware builds");
#endif
  Serial.println("  help               show this help\n");
}

void processSerialCommand(String command) {
  command.trim();
  if (command.isEmpty()) {
    return;
  }

  const int separator = command.indexOf(' ');
  String verb = separator < 0 ? command : command.substring(0, separator);
  String argument = separator < 0 ? "" : command.substring(separator + 1);
  verb.toLowerCase();
  argument.trim();

#if XBAND_SIMULATION
  if (verb == "worker") {
    handleWorker(argument);
  } else if (verb == "logout") {
    handleWorker("logout");
  } else if (verb == "tag") {
    handleTag(argument);
  } else if (verb == "insert") {
    handleInsertion();
  } else if (verb == "advance") {
    gSimulationTimeOffsetMs += static_cast<std::uint32_t>(argument.toInt());
    Serial.printf("[TIME] advanced by %lu ms\n",
                  static_cast<unsigned long>(argument.toInt()));
    printResult(gController.tick(currentTimeMs()));
  } else if (verb == "cancel") {
    printResult(gController.cancelPending());
    setGateOpen(false);
  } else if (verb == "status") {
    printStatus();
  } else if (verb == "reset") {
    resetDemoData();
#else
  if (verb == "logout") {
    handleWorker("logout");
  } else if (verb == "status") {
    printStatus();
#endif
  } else if (verb == "help") {
    printHelp();
  } else {
    Serial.printf("[ERROR] Unknown command: %s\n", command.c_str());
    printHelp();
  }
}

void readSerialCommands() {
  static String input;
  while (Serial.available() > 0) {
    const char value = static_cast<char>(Serial.read());
    if (value == '\n' || value == '\r') {
      if (!input.isEmpty()) {
        processSerialCommand(input);
        input = "";
      }
    } else {
      if (input.length() >= xband::config::kSerialCommandMaxLength) {
        input = "";
        Serial.println("[ERROR] SERIAL_COMMAND_TOO_LONG");
      } else {
        input += value;
      }
    }
  }
}

void cycleWorkerButton() {
  static bool previousPressed = false;
  static std::uint32_t lastChangeMs = 0;
  const bool pressed = digitalRead(xband::config::kWorkerButtonPin) == LOW;
  const std::uint32_t nowMs = millis();

  if (pressed != previousPressed && nowMs - lastChangeMs > 50) {
    lastChangeMs = nowMs;
    previousPressed = pressed;
    if (pressed && !gController.isWaitingForInsertion()) {
      gSelectedWorkerIndex = (gSelectedWorkerIndex + 1) %
                             static_cast<int>(kWorkerCount);
      printResult(gController.selectWorker(kWorkers[gSelectedWorkerIndex]));
      Serial.printf("[WORKER] %s selected by button.\n",
                    kWorkers[gSelectedWorkerIndex]);
    }
  }
}

#if !XBAND_SIMULATION
String readRfidUid() {
  String uid;
  for (byte i = 0; i < gRfid.uid.size; ++i) {
    if (gRfid.uid.uidByte[i] < 0x10) {
      uid += "0";
    }
    uid += String(gRfid.uid.uidByte[i], HEX);
  }
  uid.toUpperCase();
  return uid;
}

void pollHardware() {
  if (gRfid.PICC_IsNewCardPresent() && gRfid.PICC_ReadCardSerial()) {
    handleTag(readRfidUid());
    gRfid.PICC_HaltA();
    gRfid.PCD_StopCrypto1();
  }

  const bool rawIr = digitalRead(xband::config::kIrSensorPin) == LOW;
  const bool irActive = xband::config::kIrActiveLow ? rawIr : !rawIr;
  if (irActive && !gLastIrActive) {
    handleInsertion();
  }
  gLastIrActive = irActive;
}
#endif

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);

  pinMode(xband::config::kGreenLedPin, OUTPUT);
  pinMode(xband::config::kRedLedPin, OUTPUT);
  pinMode(xband::config::kBuzzerPin, OUTPUT);
  pinMode(xband::config::kWorkerButtonPin, INPUT_PULLUP);
  setIndicators(false, false);

#if !XBAND_SIMULATION
  gPreferences.begin("xband-return", false);
  for (std::size_t i = 0; i < kBandCount; ++i) {
    const std::uint8_t stored = gPreferences.getUChar(
        gBands[i].bandId,
        static_cast<std::uint8_t>(gBands[i].status));
    if (stored <= static_cast<std::uint8_t>(BandStatus::kReturned)) {
      gBands[i].status = static_cast<BandStatus>(stored);
    }
  }
  pinMode(xband::config::kIrSensorPin, INPUT_PULLUP);
  SPI.begin();
  gRfid.PCD_Init();
  gGateServo.setPeriodHertz(50);
  gGateServo.attach(xband::config::kServoPin, 500, 2400);
#endif

  setGateOpen(false);
  Serial.printf("\nX-band return PoC started (%s mode).\n",
                XBAND_SIMULATION ? "SIMULATION" : "HARDWARE");
  printHelp();
  printStatus();
}

void loop() {
  readSerialCommands();
  cycleWorkerButton();

#if !XBAND_SIMULATION
  pollHardware();
#endif

  printResult(gController.tick(currentTimeMs()));
  delay(5);
}

#pragma once

#include <cstddef>
#include <cstdint>

#ifndef XBAND_SIMULATION
#define XBAND_SIMULATION 1
#endif

namespace xband {
namespace config {

constexpr std::uint32_t kInsertionTimeoutMs = 5000;
constexpr std::size_t kSerialCommandMaxLength = 128;

// ESP32 DevKit V1 pin map.
constexpr int kRfidSsPin = 5;
constexpr int kRfidRstPin = 22;
constexpr int kIrSensorPin = 32;
constexpr int kWorkerButtonPin = 33;
constexpr int kServoPin = 25;
constexpr int kGreenLedPin = 26;
constexpr int kRedLedPin = 27;
constexpr int kBuzzerPin = 14;

constexpr int kGateClosedAngle = 0;
constexpr int kGateOpenAngle = 90;

// Most break-beam modules pull LOW when the beam is interrupted.
constexpr bool kIrActiveLow = true;

}  // namespace config
}  // namespace xband

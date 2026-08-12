#pragma once

#include <cstddef>
#include <cstdint>

namespace xband {

enum class BandStatus {
  kCheckedOut,
  kReturned,
};

enum class ReturnResult {
  kNone,
  kWorkerSelected,
  kWorkerLoggedOut,
  kAccepted,
  kSuccess,
  kNoWorker,
  kUnknownBand,
  kWrongWorker,
  kDuplicate,
  kBusy,
  kNotWaitingForInsertion,
  kTimeout,
  kCancelled,
};

struct BandRecord {
  const char* bandId;
  const char* uid;
  const char* assignedWorkerId;
  BandStatus status;
};

class ReturnController {
 public:
  ReturnController(BandRecord* bands,
                   std::size_t bandCount,
                   std::uint32_t insertionTimeoutMs);

  ReturnResult selectWorker(const char* workerId);
  ReturnResult logoutWorker();
  ReturnResult scanBand(const char* uid, std::uint32_t nowMs);
  ReturnResult confirmInsertion(std::uint32_t nowMs);
  ReturnResult tick(std::uint32_t nowMs);
  ReturnResult cancelPending();

  const char* activeWorkerId() const;
  const BandRecord* pendingBand() const;
  bool isWaitingForInsertion() const;

 private:
  int findBandIndex(const char* uid) const;
  void clearPending();
  static bool equalsIgnoreCase(const char* lhs, const char* rhs);
  static bool deadlineReached(std::uint32_t nowMs, std::uint32_t deadlineMs);

  BandRecord* bands_;
  std::size_t bandCount_;
  std::uint32_t insertionTimeoutMs_;
  const char* activeWorkerId_;
  int pendingBandIndex_;
  std::uint32_t pendingDeadlineMs_;
};

const char* toString(ReturnResult result);
const char* toString(BandStatus status);

}  // namespace xband

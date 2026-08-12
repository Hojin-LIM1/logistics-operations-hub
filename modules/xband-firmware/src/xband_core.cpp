#include "xband_core.h"

#include <cctype>
#include <cstring>

namespace xband {

ReturnController::ReturnController(BandRecord* bands,
                                   std::size_t bandCount,
                                   std::uint32_t insertionTimeoutMs)
    : bands_(bands),
      bandCount_(bandCount),
      insertionTimeoutMs_(insertionTimeoutMs),
      activeWorkerId_(nullptr),
      pendingBandIndex_(-1),
      pendingDeadlineMs_(0) {}

ReturnResult ReturnController::selectWorker(const char* workerId) {
  if (isWaitingForInsertion()) {
    return ReturnResult::kBusy;
  }
  if (workerId == nullptr || workerId[0] == '\0') {
    return logoutWorker();
  }
  activeWorkerId_ = workerId;
  return ReturnResult::kWorkerSelected;
}

ReturnResult ReturnController::logoutWorker() {
  if (isWaitingForInsertion()) {
    return ReturnResult::kBusy;
  }
  activeWorkerId_ = nullptr;
  return ReturnResult::kWorkerLoggedOut;
}

ReturnResult ReturnController::scanBand(const char* uid, std::uint32_t nowMs) {
  if (isWaitingForInsertion()) {
    return ReturnResult::kBusy;
  }
  if (activeWorkerId_ == nullptr) {
    return ReturnResult::kNoWorker;
  }

  const int bandIndex = findBandIndex(uid);
  if (bandIndex < 0) {
    return ReturnResult::kUnknownBand;
  }

  BandRecord& band = bands_[bandIndex];
  if (band.status == BandStatus::kReturned) {
    return ReturnResult::kDuplicate;
  }
  if (!equalsIgnoreCase(band.assignedWorkerId, activeWorkerId_)) {
    return ReturnResult::kWrongWorker;
  }

  pendingBandIndex_ = bandIndex;
  pendingDeadlineMs_ = nowMs + insertionTimeoutMs_;
  return ReturnResult::kAccepted;
}

ReturnResult ReturnController::confirmInsertion(std::uint32_t nowMs) {
  if (!isWaitingForInsertion()) {
    return ReturnResult::kNotWaitingForInsertion;
  }
  if (deadlineReached(nowMs, pendingDeadlineMs_)) {
    clearPending();
    return ReturnResult::kTimeout;
  }

  bands_[pendingBandIndex_].status = BandStatus::kReturned;
  clearPending();
  return ReturnResult::kSuccess;
}

ReturnResult ReturnController::tick(std::uint32_t nowMs) {
  if (isWaitingForInsertion() && deadlineReached(nowMs, pendingDeadlineMs_)) {
    clearPending();
    return ReturnResult::kTimeout;
  }
  return ReturnResult::kNone;
}

ReturnResult ReturnController::cancelPending() {
  if (!isWaitingForInsertion()) {
    return ReturnResult::kNotWaitingForInsertion;
  }
  clearPending();
  return ReturnResult::kCancelled;
}

const char* ReturnController::activeWorkerId() const {
  return activeWorkerId_;
}

const BandRecord* ReturnController::pendingBand() const {
  if (!isWaitingForInsertion()) {
    return nullptr;
  }
  return &bands_[pendingBandIndex_];
}

bool ReturnController::isWaitingForInsertion() const {
  return pendingBandIndex_ >= 0;
}

int ReturnController::findBandIndex(const char* uid) const {
  if (uid == nullptr) {
    return -1;
  }
  for (std::size_t i = 0; i < bandCount_; ++i) {
    if (equalsIgnoreCase(bands_[i].uid, uid)) {
      return static_cast<int>(i);
    }
  }
  return -1;
}

void ReturnController::clearPending() {
  pendingBandIndex_ = -1;
  pendingDeadlineMs_ = 0;
}

bool ReturnController::equalsIgnoreCase(const char* lhs, const char* rhs) {
  if (lhs == nullptr || rhs == nullptr) {
    return lhs == rhs;
  }
  while (*lhs != '\0' && *rhs != '\0') {
    const unsigned char left = static_cast<unsigned char>(*lhs);
    const unsigned char right = static_cast<unsigned char>(*rhs);
    if (std::toupper(left) != std::toupper(right)) {
      return false;
    }
    ++lhs;
    ++rhs;
  }
  return *lhs == *rhs;
}

bool ReturnController::deadlineReached(std::uint32_t nowMs,
                                       std::uint32_t deadlineMs) {
  return static_cast<std::int32_t>(nowMs - deadlineMs) >= 0;
}

const char* toString(ReturnResult result) {
  switch (result) {
    case ReturnResult::kNone:
      return "NONE";
    case ReturnResult::kWorkerSelected:
      return "WORKER_SELECTED";
    case ReturnResult::kWorkerLoggedOut:
      return "WORKER_LOGGED_OUT";
    case ReturnResult::kAccepted:
      return "BAND_ACCEPTED_WAITING_FOR_INSERTION";
    case ReturnResult::kSuccess:
      return "RETURN_SUCCESS";
    case ReturnResult::kNoWorker:
      return "NO_WORKER";
    case ReturnResult::kUnknownBand:
      return "UNKNOWN_BAND";
    case ReturnResult::kWrongWorker:
      return "WRONG_WORKER";
    case ReturnResult::kDuplicate:
      return "DUPLICATE_RETURN";
    case ReturnResult::kBusy:
      return "BUSY";
    case ReturnResult::kNotWaitingForInsertion:
      return "NOT_WAITING_FOR_INSERTION";
    case ReturnResult::kTimeout:
      return "INSERTION_TIMEOUT";
    case ReturnResult::kCancelled:
      return "CANCELLED";
  }
  return "UNKNOWN_RESULT";
}

const char* toString(BandStatus status) {
  switch (status) {
    case BandStatus::kCheckedOut:
      return "CHECKED_OUT";
    case BandStatus::kReturned:
      return "RETURNED_PENDING_INSPECTION";
  }
  return "UNKNOWN_STATUS";
}

}  // namespace xband

#include <unity.h>

#include "xband_core.h"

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

void resetBands() {
  gBands[0].status = BandStatus::kCheckedOut;
  gBands[1].status = BandStatus::kCheckedOut;
  gBands[2].status = BandStatus::kReturned;
}

void test_requires_worker_before_scan() {
  ReturnController controller(gBands, kBandCount, 5000);
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kNoWorker),
                        static_cast<int>(controller.scanBand("04A1B2C3", 100)));
}

void test_normal_return_marks_band_returned() {
  ReturnController controller(gBands, kBandCount, 5000);
  controller.selectWorker("W001");
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kAccepted),
                        static_cast<int>(controller.scanBand("04A1B2C3", 100)));
  TEST_ASSERT_TRUE(controller.isWaitingForInsertion());
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kSuccess),
                        static_cast<int>(controller.confirmInsertion(200)));
  TEST_ASSERT_EQUAL_INT(static_cast<int>(BandStatus::kReturned),
                        static_cast<int>(gBands[0].status));
}

void test_wrong_worker_is_rejected() {
  ReturnController controller(gBands, kBandCount, 5000);
  controller.selectWorker("W002");
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kWrongWorker),
                        static_cast<int>(controller.scanBand("04A1B2C3", 100)));
  TEST_ASSERT_FALSE(controller.isWaitingForInsertion());
}

void test_duplicate_return_is_rejected() {
  ReturnController controller(gBands, kBandCount, 5000);
  controller.selectWorker("W001");
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kDuplicate),
                        static_cast<int>(controller.scanBand("04112233", 100)));
}

void test_unknown_band_is_rejected() {
  ReturnController controller(gBands, kBandCount, 5000);
  controller.selectWorker("W001");
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kUnknownBand),
                        static_cast<int>(controller.scanBand("DEADBEEF", 100)));
}

void test_timeout_does_not_return_band() {
  ReturnController controller(gBands, kBandCount, 5000);
  controller.selectWorker("W001");
  controller.scanBand("04A1B2C3", 100);
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kTimeout),
                        static_cast<int>(controller.tick(5100)));
  TEST_ASSERT_EQUAL_INT(static_cast<int>(BandStatus::kCheckedOut),
                        static_cast<int>(gBands[0].status));
  TEST_ASSERT_FALSE(controller.isWaitingForInsertion());
}

void test_millis_wraparound_timeout_is_safe() {
  ReturnController controller(gBands, kBandCount, 5000);
  controller.selectWorker("W001");
  const std::uint32_t nearWrap = 0xFFFFFF00u;
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kAccepted),
                        static_cast<int>(controller.scanBand("04A1B2C3", nearWrap)));
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kNone),
                        static_cast<int>(controller.tick(nearWrap + 4999u)));
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kTimeout),
                        static_cast<int>(controller.tick(nearWrap + 5000u)));
}

void test_pending_return_blocks_worker_switch_and_second_scan() {
  ReturnController controller(gBands, kBandCount, 5000);
  controller.selectWorker("W001");
  controller.scanBand("04A1B2C3", 100);
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kBusy),
                        static_cast<int>(controller.selectWorker("W002")));
  TEST_ASSERT_EQUAL_INT(static_cast<int>(ReturnResult::kBusy),
                        static_cast<int>(controller.scanBand("04332211", 200)));
}

}  // namespace

void setUp() {
  resetBands();
}

void tearDown() {}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_requires_worker_before_scan);
  RUN_TEST(test_normal_return_marks_band_returned);
  RUN_TEST(test_wrong_worker_is_rejected);
  RUN_TEST(test_duplicate_return_is_rejected);
  RUN_TEST(test_unknown_band_is_rejected);
  RUN_TEST(test_timeout_does_not_return_band);
  RUN_TEST(test_millis_wraparound_timeout_is_safe);
  RUN_TEST(test_pending_return_blocks_worker_switch_and_second_scan);
  return UNITY_END();
}

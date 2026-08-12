# X밴드 반납 PoC 테스트 계획

## 테스트 전제

- 작업자 `W001`은 `BAND-001`을 대여 중이다.
- 작업자 `W002`는 `BAND-002`를 대여 중이다.
- `BAND-003`은 이미 반납된 상태이다.
- 밴드를 태그한 뒤 5초 안에 투입 센서가 감지되어야 한다.

## 시리얼 시뮬레이션 테스트

| 번호 | 입력 순서 | 예상 결과 |
|---|---|---|
| T01 | `worker W001` → `tag 04A1B2C3` → `insert` | `RETURN_SUCCESS`, BAND-001 상태 변경 |
| T02 | `reset` → `tag 04A1B2C3` | `NO_WORKER` |
| T03 | `reset` → `worker W002` → `tag 04A1B2C3` | `WRONG_WORKER` |
| T04 | `reset` → `worker W001` → `tag 04112233` | `DUPLICATE_RETURN` |
| T05 | `reset` → `worker W001` → `tag DEADBEEF` | `UNKNOWN_BAND` |
| T06 | `reset` → `worker W001` → `tag 04A1B2C3` → `advance 6000` | `INSERTION_TIMEOUT`, BAND-001은 대여 중 유지 |
| T07 | `reset` → `worker W001` → `insert` | `NOT_WAITING_FOR_INSERTION` |
| T08 | `reset` → `worker W001` → `tag 04A1B2C3` → 다시 `tag 04332211` | 두 번째 입력은 `BUSY` |

각 테스트 후 `status` 명령으로 내부 상태를 확인한다.

## 실물 하드웨어 테스트

1. RC522에서 세 개 태그의 UID를 읽고 `main.cpp`의 데모 UID를 실제 값으로 교체한다.
2. 정상 태그를 인식했을 때만 서보 게이트가 열린다.
3. 5초 안에 적외선 센서를 가리면 게이트가 닫히고 초록 LED가 켜진다.
4. 투입하지 않으면 5초 후 게이트가 닫히고 빨간 LED가 켜진다.
5. 동일 태그를 다시 인식하면 중복 반납으로 거절된다.
6. 센서가 계속 가려진 상태에서는 신규 투입 이벤트가 반복 생성되지 않는다.
7. ESP32를 재부팅했을 때 게이트가 닫힌 안전 상태로 시작한다.
8. 반납 완료 후 ESP32를 재부팅해도 동일 밴드가 `RETURNED_PENDING_INSPECTION` 상태로 복원된다.
9. `esp32-hardware` 빌드에서 `worker`, `tag`, `insert`, `advance`, `cancel`, `reset` 명령이 모두 거절된다.

## 1차 합격 기준

- 정상 반납 30회 연속 성공
- 태그만 인식하고 미투입한 경우 반납 완료 0건
- 미등록·다른 작업자·중복 태그의 잘못된 승인 0건
- 재부팅 시 서보 게이트가 열린 채로 유지되지 않음
- 작업자 선택부터 반납까지 평균 10초 이내

> 실물 모드는 반납 상태를 Preferences(NVS)에 저장한다. 태그·작업자 마스터와 서버 이벤트는 아직 펌웨어에 고정되어 있으므로, 현장 운영 전 서버 동기화 및 오프라인 재전송 검증이 필요하다.

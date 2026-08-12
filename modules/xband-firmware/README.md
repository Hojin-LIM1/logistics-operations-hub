# X밴드 반납 관리 ESP32 PoC

VS Code와 PlatformIO에서 실행하는 X밴드 반납 시스템 초안입니다. 기본 환경은 실제 부품 없이 시리얼 명령으로 업무 흐름을 시험하는 `esp32-sim`입니다. `esp32-hardware` 환경으로 바꾸면 RC522, 적외선 센서, 서보모터를 사용할 수 있습니다.

## 이번 초안에서 검증하는 것

- 작업자 선택 후 본인에게 대여된 밴드만 반납 허용
- 미등록, 다른 작업자 소유, 이미 반납된 밴드 차단
- 밴드 인식 후 실제 투입이 있어야 상태 변경
- 5초 안에 투입되지 않으면 자동 취소
- 실물 모드의 반납 상태를 ESP32 Preferences(NVS)에 저장해 재부팅 후 복원
- 실물 빌드에서 상태를 조작하는 시뮬레이션 명령 차단
- 동일 로직에 대한 PC 단위 테스트

아직 포함하지 않은 기능은 로드셀, 실제 사원증 리더기, 화면, Wi-Fi 서버 동기화와 관리자 대시보드입니다. NVS에는 현재 밴드의 반납 상태만 저장하며, 태그·작업자 마스터와 이벤트 재전송은 다음 단계 범위입니다.

필요 부품과 단계별 예산은 [docs/bom.md](docs/bom.md)에 정리되어 있습니다.

## 프로젝트 열기

1. VS Code에 PlatformIO IDE 확장을 설치합니다.
2. **Open Folder**로 이 폴더를 엽니다.
3. ESP32를 USB로 연결합니다.
4. 하단 환경에서 `esp32-sim`을 선택합니다.
5. Upload를 실행한 뒤 Serial Monitor를 115200 baud로 엽니다.

## 시뮬레이션 빠른 확인

`esp32-sim` 시리얼 모니터에서 줄바꿈과 함께 아래 명령을 차례로 입력합니다. `worker`, `tag`, `insert`, `advance`, `cancel`, `reset`은 시뮬레이션 빌드에서만 허용됩니다.

```text
worker W001
tag 04A1B2C3
insert
status
```

정상이면 `BAND_ACCEPTED_WAITING_FOR_INSERTION` 다음에 `RETURN_SUCCESS`가 출력되고, `BAND-001` 상태가 `RETURNED_PENDING_INSPECTION`으로 바뀝니다.

오류 흐름 예시는 다음과 같습니다.

```text
reset
worker W002
tag 04A1B2C3
```

이 경우 `WRONG_WORKER`가 출력되어야 합니다. 전체 명령은 `help`, 전체 테스트 시나리오는 [docs/test-plan.md](docs/test-plan.md)를 확인합니다.

## 단위 테스트

PlatformIO 터미널에서 실행합니다.

```powershell
pio test -e native
```

정상 반납, 작업자 미선택, 다른 작업자, 중복, 미등록, 투입 시간초과, `millis()` 오버플로, 처리 중 작업자/태그 변경 차단까지 총 8개 테스트가 포함되어 있습니다.

`native` 테스트는 PC에 GCC/MinGW 같은 데스크톱 C++ 컴파일러가 있어야 실행됩니다. 컴파일러가 없는 Windows에서는 펌웨어 빌드와 별개로 `gcc is not recognized` 오류가 발생할 수 있습니다.

## 실물 모드 전환

PlatformIO 환경에서 `esp32-hardware`를 선택해 빌드·업로드합니다. 이 환경은 MFRC522와 ESP32Servo 라이브러리를 자동으로 추가합니다.

### ESP32 DevKit V1 배선

| 부품 | 부품 핀 | ESP32 핀 | 주의사항 |
|---|---|---|---|
| RC522 | SDA/SS | GPIO 5 | SPI 선택 핀 |
| RC522 | SCK | GPIO 18 | 기본 VSPI |
| RC522 | MOSI | GPIO 23 | 기본 VSPI |
| RC522 | MISO | GPIO 19 | 기본 VSPI |
| RC522 | RST | GPIO 22 | 설정에서 변경 가능 |
| RC522 | 3.3V | 3V3 | **5V 연결 금지** |
| RC522 | GND | GND | 공통 접지 |
| 적외선 센서 | OUT | GPIO 32 | 기본값은 투입 시 LOW |
| 작업자 선택 버튼 | 한쪽 | GPIO 33 | 다른 쪽은 GND |
| 서보 신호 | Signal | GPIO 25 | 서보 전원은 별도 5V |
| 초록 LED | Anode | GPIO 26 | 220Ω 저항 사용 |
| 빨간 LED | Anode | GPIO 27 | 220Ω 저항 사용 |
| 능동 부저 | Signal | GPIO 14 | 모듈 정격 확인 |

<div align="center">

**서보를 ESP32의 3.3V 핀에서 구동하지 마세요.** 서보에는 별도 5V 전원을 사용하고, 그 전원의 GND와 ESP32 GND만 공통으로 연결합니다.

</div>

## 실제 태그 UID 등록

RC522에서 읽힌 UID를 `src/main.cpp`의 `gBands` 배열에 입력합니다.

```cpp
BandRecord gBands[] = {
    {"BAND-001", "실제_UID", "W001", BandStatus::kCheckedOut},
};
```

UID는 공백과 콜론 없이 대문자로 저장하는 것을 권장합니다.

## 코드 구조

```text
include/config.h               핀과 시간 설정
include/xband_core.h           하드웨어 독립 업무 로직
src/xband_core.cpp             반납 상태 처리
src/main.cpp                   시리얼·RFID·센서·서보 연결
test/test_core/test_main.cpp   PC 단위 테스트
docs/test-plan.md              수동·실물 시험 절차
```

## 다음 개발 순서

1. 실제 밴드에 붙일 NFC 태그의 굴곡·땀·세척 내구성 시험
2. HX711 로드셀로 적외선 센서 결과 교차 검증
3. QR 또는 사원증 리더기로 작업자 버튼 교체
4. Wi-Fi 연결과 오프라인 이벤트 재전송
5. 관리자 웹 대시보드 연결

## 작성 환경 검증 기록

- 검증일: 2026-08-06
- PlatformIO Core: 6.1.19
- Espressif 32 플랫폼: 7.0.1
- MFRC522: 1.4.12
- ESP32Servo: 3.2.1
- `esp32-sim`: 빌드 성공, RAM 6.6%, Flash 21.2%
- `esp32-hardware`: 빌드 성공, RAM 6.7%, Flash 23.0%
- PC 단위 테스트: 테스트 6개 작성 완료. 현재 검증 PC에 데스크톱 GCC가 없어 실행은 보류

### 2026-08-10 통합 리팩터링 검증

- PC 단위 테스트를 8개로 확대하고 실물 모드 시뮬레이션 명령 차단 및 NVS 상태 저장을 추가했다.
- 현재 통합 검증 PC에는 PlatformIO/GCC가 없고 도구 체인 설치도 완료되지 않아, 변경 후 8개 테스트와 펌웨어 재빌드는 미실행 상태다.
- 따라서 위 2026-08-06 빌드 성공 기록을 이번 변경의 검증 근거로 재사용하지 않는다. 실제 ESP32 업로드·30회 반복 시험 전까지는 PoC로 취급한다.

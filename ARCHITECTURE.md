# Architecture

## 1. 통합 방식

`Logistics Operations Hub`는 런처가 모듈의 수명주기와 공통 실행 이력을 관리하는 모듈형 데스크톱 허브다.

```text
WinForms Hub
├─ Python 출퇴근 GUI ── openpyxl/pandas
├─ Waitress(1 thread) ── Django 반품 모듈 ── external SQLite
├─ C# 입고 대조 EXE ── Excel COM
└─ SerialPort ── ESP32 X밴드 펌웨어
             └─ common JSONL execution history
```

네 모듈을 한 런타임으로 재작성하지 않은 이유는 다음과 같다.

- Excel COM과 ESP32 펌웨어는 프로세스·장비 장애 경계가 다르다.
- 기존 검증된 도메인 로직을 언어 변환하면서 생기는 회귀 위험이 통합 이득보다 크다.
- 모듈 하나가 실패해도 나머지 업무와 런처는 계속 사용할 수 있어야 한다.
- 포트폴리오의 목표는 기술 스택 통일이 아니라 경계, 운영 계약, 검증 가능성을 보여주는 것이다.

## 2. 로컬 데이터와 실행 이력

반품 DB, 서버 로그, 설치별 Secret Key, 공통 이력은 기본적으로 아래에 저장한다.

```text
%LocalAppData%\LogisticsOperationsHub
├─ returns.sqlite3
├─ local.secret
├─ logs\
└─ history\
   ├─ launcher.jsonl
   ├─ attendance.jsonl
   ├─ returns.jsonl
   └─ inbound.jsonl
```

`LOGISTICS_DATA_DIR`와 `LOGISTICS_HISTORY_DIR`로 테스트·휴대형 환경을 분리할 수 있다. 이력 스키마는 `schema_version`, `event_id`, `timestamp`, `run_id`, `module`, `action`, `status`, `summary`, `host`, `app_version`을 공통 필드로 사용한다.

출퇴근 이력은 전체 경로, 작업자 이름, 출퇴근 시각을 저장하지 않는다. 입력 파일명과 SHA-256, 집계 건수만 기록한다. 반품 이력도 고객 식별자나 사유 원문을 기록하지 않는다.

## 3. SQLite 동시성 계약

로컬 반품 프로필은 다음 조건에서만 지원한다.

- 한 대의 PC
- `127.0.0.1` loopback 바인딩
- Waitress worker thread 1개
- SQLite `transaction_mode=IMMEDIATE`, timeout 20초
- 별도 Celery worker나 두 번째 Django 서버 없음

SQLite는 `SELECT ... FOR UPDATE` 행 잠금을 지원하지 않는다. 따라서 로컬 프로필의 안전성은 행 잠금이 아니라 단일 요청 실행과 SQLite write transaction 직렬화에 의존한다. 코드의 `select_for_update()`는 PostgreSQL 프로필에서만 실제 행 잠금이 된다.

다중 사용자·다중 worker·외부 API 배포로 범위를 확장할 때는 PostgreSQL 전환 및 동시성 통합 테스트를 출시 게이트로 둔다. `config.settings_production`은 그 서버형 프로필을 위한 별도 설정이며 로컬 실행 스크립트에서는 사용하지 않는다.

## 4. 반품 수직 흐름

운영 UI는 도메인 서비스를 우회해 모델을 직접 수정하지 않는다.

```text
Requested → Approved → Pickup requested → In transit
          → Received → Inspected → Refund pending → Completed
```

접수, 상태 전이, 환불 계산·요청, Outbox 처리는 기존 서비스 계층을 호출한다. 멱등키, 상태 전이 권한, 환불 상한, Outbox 성공/실패 기록도 동일 경계를 통과한다.

## 5. 장애 격리와 검증

- 이력 파일 쓰기 실패는 실제 Excel/반품 업무 결과를 롤백하지 않는다.
- 출퇴근 결과는 임시 파일을 거친 뒤 네 산출물을 트랜잭션처럼 게시한다.
- 입고는 원본을 읽기 전용으로 처리하고 날짜·내용 중복을 fail-closed로 차단한다.
- X밴드는 태그 인식만으로 반납 완료하지 않고 제한 시간 내 물리 투입을 요구한다.
- 실행파일과 소스의 SHA-256은 `BUILD-MANIFEST.sha256`으로 연결한다.

## 6. 남은 기술 부채

- 실제 PostgreSQL에서 환불 경쟁 요청과 Outbox `SKIP LOCKED`를 검증해야 한다.
- 실제 PG·택배·OTP adapter 및 재시도 정책이 필요하다.
- ESP32 변경분은 PlatformIO 도구 체인과 실제 보드에서 재빌드·30회 반복 시험이 필요하다.
- 런처는 WinForms 특성상 화면 조립 코드가 크다. 실행 이력 저장소는 분리했으나 프로세스/시리얼 오케스트레이터 추가 분리는 후속 범위다.

# Return Automation Backend + Local Operations UI

현재 버전: **0.2.3**

Notion의 **반품 앱 기술 스택 (Python/Django)** 문서를 Phase 1 코드로 옮긴 Django 5.2 LTS 모듈형 모놀리스 초안입니다. 0.2.0에서는 초기 리뷰에서 발견된 환불 정합성, 역할 권한, Outbox 임대 경쟁 문제를 보강했습니다.

## 구현된 범위

- Custom User와 고객 Identity 확장 지점
- 주문·주문 품목·결제 스냅샷
- 반품 생성, 수량 재검증, 멱등키와 요청 해시
- 잠정 상태 전이와 append-only 상태 이력
- 환불 계산 순수 함수와 formula version 스냅샷
- 결제 단위 환불 예약, 중복·초과 환불 방지
- 반품별 승인 환불액과 부분 환불 완료 조건
- 역할별 상태 전이·환불 요청 권한
- PostgreSQL Outbox 모델, 임대·재시도·Dead Letter 상태
- lease token 기반 stale worker 차단
- Mock PG Adapter와 동기 Outbox 처리 명령
- 감사 로그와 고객·운영자 QuerySet 분리
- 로그인 기반 운영 UI와 반품 접수→환불 완료 수직 흐름
- loopback Waitress 1-thread/SQLite `IMMEDIATE` 단독 PC 프로필
- 외부 데이터 폴더, 설치별 Secret Key, 개인정보 최소화 통합 실행 이력
- 핵심 도메인·통합 테스트

## 의도적으로 제외한 범위

- 고객 OTP 인증의 실제 발송·검증
- 실제 택배·PG·알림 Provider
- Celery·Redis와 DRF Webhook
- 운영자 MFA와 2인 승인
- 최종 환불 정책과 최종 상태 코드
- 고객용 셀프서비스 화면과 대량 운영 기능

위 항목은 원본 문서에서 미확정이거나 Phase 2 이후로 정의되어 있습니다.

## 빠른 실행

Python 3.12와 uv를 기준으로 합니다.

```powershell
uv sync --extra dev
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

위 명령은 개발용입니다. 통합 앱의 단독 PC 운영은 루트의 `scripts\start_returns.ps1`이 `config.settings_local`과 Waitress를 사용합니다. 운영 화면은 `http://127.0.0.1:8765/operations/returns/`입니다.

기본 로컬 실행과 테스트는 SQLite를 사용합니다. PostgreSQL 동작은 다음과 같이 확인합니다.

```powershell
docker compose up -d db
$env:DB_ENGINE="postgresql"
$env:DB_NAME="returns"
$env:DB_USER="returns"
$env:DB_PASSWORD="returns"
$env:DB_HOST="localhost"
uv run python manage.py migrate
uv run pytest
```

상태 확인: `GET /health/`

응답에는 현재 애플리케이션 버전이 포함됩니다.

## 테스트와 품질 검사

```powershell
uv run pytest
uv run ruff check .
uv run python manage.py makemigrations --check
uv run python manage.py check
```

## Outbox Phase 1 실행

Celery를 붙이기 전에는 관리 명령이 Publisher와 Worker 역할을 동기식으로 시뮬레이션합니다.

```powershell
uv run python manage.py process_outbox --limit 20
```

`refund.requested`는 Mock PG Adapter로 처리하며, 같은 멱등키를 재실행해도 Provider reference가 동일합니다. Phase 2에서는 이 명령의 claim/dispatch 경계를 Celery로 교체합니다. 업무 상태 원본은 계속 PostgreSQL의 `outbox_jobs`입니다.

## 핵심 트랜잭션

### 반품 생성

1. `(customer_identity, idempotency_key)` 기존 요청 확인
2. 동일 키의 다른 payload는 `IDEMPOTENCY_CONFLICT`
3. 대상 `OrderItem`을 `select_for_update`로 잠금
4. 주문·취소·기존 반품 수량을 다시 계산
5. 반품·품목·상태 이력·감사 로그·Outbox를 한 트랜잭션으로 커밋

### 환불 요청과 실행

1. `ReturnRequest`와 `Payment` 잠금
2. 승인 환불 잔액과 결제 잔액을 모두 확인
3. 환불 요청과 Outbox를 함께 커밋
4. 외부 Adapter는 DB 트랜잭션 밖에서 호출
5. PG가 명시적으로 성공한 경우에만 결제 금액 반영
6. 성공 합계가 승인 환불액과 일치할 때만 반품 완료

## 운영 설정 점검

운영 환경은 `config.settings_production`을 사용하며 충분히 긴 Secret Key, 허용 Host, HTTPS 설정을 강제합니다.

```powershell
$env:DJANGO_SETTINGS_MODULE="config.settings_production"
$env:DJANGO_SECRET_KEY="replace-with-at-least-50-random-characters-before-deploy"
$env:DJANGO_ALLOWED_HOSTS="returns.example.com"
uv run python manage.py check --deploy
```

`DJANGO_SECURE_HSTS_PRELOAD=true`는 모든 하위 도메인이 HTTPS를 영구 지원하는지 확인한 뒤에만 설정합니다. 설정하지 않으면 Django 배포 검사에 preload 경고 하나가 남는 것이 정상입니다.

## 중요한 가정

- 상태 코드는 원본 정책 확정 전의 **잠정 목록**입니다.
- `draft-v1` 환불식은 `상품 기준액 - 배분 할인 - 반품 배송비 - 기타 공제`입니다.
- 비회원 Identity는 모델 확장 지점만 제공하며 실제 OTP 검증 전에는 운영 사용이 불가합니다.
- 통합 앱의 SQLite 프로필은 한 PC, Waitress 1-thread, `BEGIN IMMEDIATE`, 별도 worker 없음이 지원 계약입니다. SQLite에서는 `select_for_update()`가 행 잠금을 제공하지 않습니다.
- 다중 사용자/worker 배포는 PostgreSQL에서 행 잠금과 경쟁 요청 통합 테스트를 통과해야 합니다.
- 감사 로그의 append-only 규칙은 애플리케이션 계층 초안입니다. 운영 환경에서는 DB 권한 분리 또는 별도 감사 저장소가 필요합니다.

## 비관적 테스트 결함 보정

0.2.3에서는 0.2.2에서 `strict xfail`로 발견한 다음 경계를 모두 해결했습니다.

- `NaN`, `Infinity` 환불 입력을 `NON_FINITE_REFUND_COMPONENT`로 거절
- 빈 값·공백·121자 이상 환불 멱등키를 `INVALID_IDEMPOTENCY_KEY`로 거절
- 동일 Outbox dedupe key의 event 내용이 다르면 `OUTBOX_DEDUPE_CONFLICT`로 거절

기존 `xfail`은 모두 일반 회귀 테스트로 전환했습니다.

버전별 변경 사항은 [CHANGELOG.md](CHANGELOG.md)를 참고하세요.

상세 구현 계획과 다음 단계는 [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)를 참고하세요.

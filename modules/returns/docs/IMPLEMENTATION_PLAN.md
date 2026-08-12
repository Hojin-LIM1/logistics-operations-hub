# Implementation Plan: 반품 자동화 Python 백엔드

## 개요

고객 반품 신청부터 운영 승인, 검수, 환불 요청과 실패 복구까지를 Django 모듈형 모놀리스로 구현한다. 이번 산출물은 Phase 1 도메인과 단독 PC 운영 UI이며 외부 Provider와 고객용 UI는 교체 가능한 경계로 남긴다.

현재 기준 버전은 **0.2.3**이다.

## 요구사항 요약

### 기능 요구사항

- 고객 소유 주문만 반품할 수 있어야 한다.
- 이미 취소·반품된 수량을 제외하고 잔여 반품 수량을 검증해야 한다.
- 동일 멱등키와 동일 요청은 최초 결과를 반환해야 한다.
- 상태 변경은 허용된 전이만 수행해야 한다.
- 환불 계산 근거와 formula version을 저장해야 한다.
- 환불액이 잔여 결제액을 초과하지 않아야 한다.
- 외부 작업은 업무 트랜잭션과 함께 Outbox에 기록해야 한다.

### 비기능 요구사항

- 상태·수량·금액 변경은 `transaction.atomic`으로 묶는다.
- PostgreSQL에서는 `select_for_update`로 경쟁 요청을 직렬화한다.
- 고객 목록은 Identity 조건으로 필터링하고 운영자 역할은 별도 Selector에서 제한한다.
- 감사 로그와 Outbox payload에는 원문 개인정보를 넣지 않는다.

### 인수 기준

- [x] 동일 반품 요청 재전송 시 레코드가 중복 생성되지 않는다.
- [x] 동일 멱등키의 다른 payload가 거절된다.
- [x] 잔여 수량을 초과한 반품이 거절된다.
- [x] 허용되지 않은 상태 전이가 거절된다.
- [x] 환불 계산 근거와 버전이 저장된다.
- [x] 처리 중 환불을 포함해 잔여 결제액을 초과할 수 없다.
- [x] 반품·환불 업무 이벤트가 Outbox에 생성된다.
- [x] Mock PG 처리 후 결제·환불·반품 상태가 함께 완료된다.
- [x] 승인 환불액을 초과한 요청이 거절된다.
- [x] PG 대기·불명 응답은 결제 금액에 반영되지 않는다.
- [x] 역할이 없는 사용자는 상태 변경·환불 요청을 수행할 수 없다.
- [x] 임대가 만료된 Outbox 작업자는 최신 상태를 덮어쓸 수 없다.

## 구현 단계

### Phase 1 — Core MVP

- [x] Django 5.2 LTS 프로젝트와 Custom User
- [x] 주문·품목·결제 스냅샷
- [x] 반품·상태 이력·감사·Outbox 모델
- [x] 반품 생성과 잠정 상태 머신
- [x] 환불 계산과 Mock 환불 실행
- [x] pytest 핵심 시나리오
- [x] 운영자 Template 화면과 전체 반품 수직 흐름
- [ ] 고객용 Template/HTMX 화면

### Phase 2 — Reliability Demo

- [ ] PostgreSQL 동시 요청 통합 테스트
- [ ] Celery + Redis Publisher/Worker
- [ ] 임대 만료, 재시도, Dead Letter 운영 화면
- [ ] DRF Webhook 서명·중복·역순 이벤트 검증
- [ ] Playwright Python E2E

### Phase 3 — External Integration

- [ ] 실제 PG 또는 택배 Sandbox 한 곳 연결
- [ ] 결과 불명 거래 조회와 대사
- [ ] S3 호환 비공개 파일과 만료 URL
- [ ] 운영자 MFA·2인 승인

## 0.2.0 리팩터링 결과

- 승인 환불액을 `ReturnRequest`에 저장하고 예상액 이하로 제한했다.
- 환불 성공 누계가 승인액과 일치할 때만 `COMPLETED`로 전환한다.
- PG 결과 상태를 강타입으로 정의하고 성공 외 상태의 금액 반영을 차단했다.
- 상태 전이별 역할과 고객 본인 취소 권한을 서비스 계층에서 검증한다.
- Outbox 완료 갱신에 lease token compare-and-set을 적용했다.
- 핵심 원장 Admin과 감사 로그의 수정 우회 경로를 제한했다.

## 0.2.2 비관적 테스트 결과

- Outbox 저장 실패 시 반품 생성·상태 변경·환불 요청 전체가 롤백됨을 검증했다.
- 정의되지 않은 PG 상태가 결제 금액을 변경하지 않고 `UNKNOWN`으로 격리됨을 검증했다.
- 허용되지 않은 전체 상태 전이 조합이 현재 상태를 보존함을 검증했다.
- 9건의 부분 환불이 승인 합계를 넘지 않고 정확한 합계에서만 완료됨을 검증했다.
- stale worker 실패 결과와 대용량 오류 저장 경계를 검증했다.
- 비정상 Decimal, 빈 환불 멱등키, Outbox payload 충돌을 알려진 위험으로 등록했다.

## 0.2.3 결함 보정 결과

- 모든 환불 계산 구성요소가 유한한 Decimal인지 먼저 검증한다.
- 반품·환불 멱등키의 빈 값, 공백, 최대 길이를 서비스 경계에서 검증한다.
- Outbox dedupe key 재사용 시 topic, aggregate, payload가 최초 이벤트와 동일한지 검증한다.
- 0.2.2의 strict xfail을 모두 일반 회귀 테스트로 전환했다.

## 명확화가 필요한 결정

- 대표 종료 상태를 `COMPLETED`로 확정할지 여부
- 회원·휴대폰 OTP·이메일 OTP 중 첫 고객 인증 방식
- 주문 시스템과 신규 앱 중 반품 원장 System of Record
- 쿠폰·포인트·무료배송·혼합 귀책 환불식
- 자동 승인 한도와 2인 승인 기준
- 증빙·감사·Provider payload 보존 기간

## 주요 위험과 완화

- **SQLite에서 행 잠금 없음**: 로컬 프로필은 Waitress 1-thread와 `BEGIN IMMEDIATE`로 쓰기를 직렬화한다. 다중 worker 전환 시 PostgreSQL 전용 `TransactionTestCase`를 배포 게이트로 추가한다.
- **상태 정책 변경**: 상태 목록과 전이표를 한 파일에서 관리하고 정책 확정 후 Migration을 만든다.
- **환불식 변경**: `formula_version`과 계산 입력 스냅샷을 보존한다.
- **중복 외부 실행**: Provider 멱등키, Outbox dedupe key, Worker 완료 확인을 함께 사용한다.

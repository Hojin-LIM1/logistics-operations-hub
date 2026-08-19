# Architecture

## 제품 경계

`PMS Inventory Operations Hub`는 PMS를 공식 기준 재고로 보는 로컬 modular monolith입니다. 독립 실행형 C# 입고 대조기는 Excel COM 어댑터로 유지하고, 운영 상태와 재고 원장은 Django 백엔드가 소유합니다.

```text
PMS 전체 스냅샷 ──> 기준 재고(Position.pms_quantity)
                           │
입고 대조 결과 ──> INBOUND │
반품 검수 완료 ──> RETURN  ├──> 불변 InventoryMovement ──> 현재 예상 재고
수동/출고/이동 ──> EVENT   │
                           │
다음 PMS 스냅샷 ───────────┴──> ReconciliationLine(차이) + 새 기준점

입고/표본 엑셀 ──> ExpiryObservation ──> 내부 중앙값/최댓값 ─┐
식약처 I1250 ────> ShelfLifeReference(검증 완료만) ──────────┼─> ExpiryAssessment
창고별 정책 ─────> ExpiryPolicy ─────────────────────────────┘
```

## 모듈

| 모듈 | 책임 | 소유 데이터 |
|---|---|---|
| `inventory` | PMS import, 재고키, 현재 projection, 원장, 대조 | `PmsImportBatch`, `InventoryItem`, `InventoryPosition`, `InventoryMovement` |
| `expiry` | 유통기한 표본, 통계 판정, 공식 기준 매핑, 사람 검토 | `ExpiryObservation`, `ExpiryAssessment`, `ShelfLifeReference`, `ExpiryPolicy` |
| `returns` | 반품 접수와 상태 전이 | `ReturnRequest`, `ReturnItem`, `ReturnStatusHistory` |
| `refunds` | 환불 계산과 멱등 실행 | `Refund` |
| `outbox` | 외부 효과의 재시도 가능한 전달 | `OutboxEvent` |
| `audit` | 운영 명령 감사 | `AuditLog` |
| C# inbound adapter | PMS/EzAdmin Excel 대조와 결과 생성 | 백엔드 데이터를 직접 소유하지 않음 |

## 불변식

1. PMS 전체 스냅샷이 없는 재고키에는 이벤트를 기록할 수 없다.
2. `expected_quantity = pms_quantity + pending_delta`이다.
3. 원장 이벤트는 update/delete할 수 없다. 정정은 반대 부호의 `REVERSAL` 이벤트다.
4. 동일 입고 파일/행과 동일 반품 품목은 멱등성 키로 한 번만 반영된다.
5. 새 PMS 스냅샷은 직전 예상값과 실제값의 차이를 남긴 뒤 새 기준점이 된다.
6. PMS 전체 스냅샷에 없는 기존 재고키는 0으로 간주한다.
7. 상품명 검색 결과만으로 공식 소비기한 기준을 자동 확정하지 않는다.
8. 공식 기준은 품목제조보고번호·바코드 또는 담당자 증빙 확인을 거친 `VERIFIED` 매핑만 판정에 사용한다.
9. 외부 API 장애는 입고/재고 원장 트랜잭션을 실패시키지 않는다. 입고는 마지막 검증 기준 또는 내부 표본만 사용한다.

## 트랜잭션 경계

- PMS import: batch, snapshot, reconciliation, position reset을 하나의 transaction으로 처리
- 재고 이벤트: idempotency 확인, movement append, position projection 갱신, audit append를 하나의 transaction으로 처리
- 반품 재입고: 한 반품의 모든 품목을 하나의 transaction으로 처리
- 입고 파일 반영: 파일의 모든 일치 행을 하나의 transaction으로 처리
- 유통기한 표본 반영: 표본 관측, 통계 스냅샷, 감사 이력을 하나의 transaction으로 처리

## 동시성 계약

로컬 배포는 한 PC, 한 Waitress process, 1 thread, SQLite `transaction_mode=IMMEDIATE`입니다. SQLite의 `select_for_update()`는 행 잠금이 아니므로 로컬 안전성은 단일 writer 실행 계약에서 나옵니다. 시작 스크립트가 이 실행 형태를 강제합니다.

프로덕션 프로필은 PostgreSQL만 허용합니다. `DB_ENGINE=postgresql`이 아니면 `ImproperlyConfigured`로 실패해 코드의 잠금 모델과 실제 DB 기능이 어긋나는 배포를 막습니다.

## 보안 경계

- loopback 전용 바인딩
- 설치별 384-bit 랜덤 Django secret
- DEBUG 비활성화
- CSRF/session cookie hardening
- 역할 기반 재고 명령: `WAREHOUSE`, `ADMIN`
- 요청 ID를 response, audit, JSONL 실행 이력에 전달
- Health check가 서비스 identity와 DB query를 함께 검증
- JSONL 실행 이력은 10MB 단위, 최대 5개 백업으로 회전

## 확장 지점

추가 기능은 PMS 테이블을 직접 수정하지 않고 `record_movement()`에 새 source adapter와 event type을 연결합니다. 유통기한처럼 수량과 다른 분석 축은 별도 관측/판정 모델을 사용하고 재고 이벤트와 같은 원본 식별자를 공유합니다. 예: 실사 모바일 입력, 출고 취합, 창고 이동, 폐기 승인, PMS API polling. 이 규칙이 새 버전의 뼈대입니다.

# New Backbone Refactoring Report

## 변경 이유

기존 통합 앱은 출퇴근, 반품, 입고 대조, X밴드를 한 런처에 모은 도구 모음이었습니다. 새 버전은 앞으로 재고 관련 기능이 누적될 수 있도록 제품의 중심을 PMS와 재고 원장으로 바꿨습니다.

## 구조 변화

| 이전 | 새 버전 |
|---|---|
| 여러 독립 프로그램 실행이 중심 | PMS 기준값과 재고 원장이 중심 |
| 출퇴근/X밴드 포함 | 핵심 범위에서 제외 |
| 반품 결과가 재고와 분리 | 검수 반품을 `RETURN_RESTOCK` 이벤트로 연결 |
| 입고 대조 결과가 Excel로 끝남 | 일치 결과를 `INBOUND` 이벤트로 연결 |
| 반품 전용 백엔드 | 재고·입고·반품 modular monolith |
| 일반 200 health check | service identity + DB query 검사 |
| 실행 이력 무제한 append | 10MB/5세대 rotation + request ID |

## 이전 리뷰 반영

- SQLite에서 `select_for_update()`가 실제 행 잠금인 것처럼 보였던 모순을 문서와 실행 계약으로 해소
- 로컬은 single process/single thread/`BEGIN IMMEDIATE`로 강제
- production profile은 PostgreSQL이 아니면 fail-fast
- 앱 버전을 실제 성숙도에 맞춰 `0.1.0 Portfolio Preview`로 설정
- 구형 `HttpWebRequest` 대신 launcher에서 `HttpClient` 사용
- 런처에서 UI, 서버 health, PowerShell process orchestration만 담당하고 Serial/출퇴근 책임 제거
- Health 응답의 의미를 검증하고 stop 스크립트의 PID/port/service 검증 유지

## 남은 경계

- 입고 C# 앱과 백엔드 사이 연결은 결과 파일 adapter 방식입니다. API 직접 전송은 다음 단계입니다.
- 로컬 SQLite는 다중 writer를 지원하는 배포가 아닙니다.
- 실제 PMS API, 실 PG/택배, 조직 SSO는 mock/수동 경계입니다.

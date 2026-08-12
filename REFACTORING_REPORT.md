# Refactoring Report

## 결론

이번 변경으로 프로젝트는 ‘실행 버튼만 모은 v1.0.0’에서 **운영 계약과 검증 증적을 갖춘 0.2.0 포트폴리오 프리뷰**로 정리됐다. 네 하위 시스템을 한 프로세스로 합치지는 않았으며, 이를 의도적인 장애·기술 경계로 문서화했다.

## 리뷰 대응

### SQLite와 `select_for_update`

리뷰 지적대로 SQLite에서 `select_for_update()`는 행 잠금이 아니다. 이를 주석만 추가해 덮지 않고 로컬 실행 프로필을 별도로 만들었다.

- Waitress thread 1
- SQLite `BEGIN IMMEDIATE`, timeout 20초
- loopback 바인딩
- 외부 worker 없음
- 다중 worker 전환 시 PostgreSQL 테스트를 출시 게이트로 명시

이 보장은 PostgreSQL 행 잠금과 동일하다고 주장하지 않는다.

### 죽은 production 설정과 DEBUG

단독 PC 스크립트는 `config.settings_local`을 명시적으로 사용한다. `DEBUG=False`, 설치별 48-byte 무작위 Secret Key, 외부 데이터 폴더를 강제한다. `settings_production`은 HTTPS/PostgreSQL 서버형 확장을 위한 별도 프로필로 문서화했다.

### 통합 수준과 버전

버전을 `0.2.0 Portfolio Preview`로 낮췄다. 런처+모듈형 데스크톱 허브라는 실제 통합 수준과 각 하위 모듈의 alpha/PoC 상태를 README에 명시했다.

### 런처 책임

공통 JSONL 실행 이력 저장소를 `RunHistory.cs`로 분리하고, 모듈/작업/상태/실행 ID를 한 화면에서 조회하게 했다. `HttpWebRequest`는 `HttpClient`로 교체했다. 프로세스·Serial 오케스트레이터의 추가 분리는 후속 기술 부채로 남겼다.

### 반품 사용 가능성

기존 서비스 계층을 직접 호출하는 운영 UI를 추가했다. 접수부터 Mock PG 환불 완료까지 브라우저에서 실제로 수행했다. 모델을 직접 수정하는 우회 UI는 만들지 않았다.

### 입고 정확성과 성능

- 원본 내용 SHA-256 중복 차단
- EzAdmin 기준일 중복 차단
- 내부 `작업일자`와 파일명 기준일 교차 검증
- 복합키 인덱스로 매칭 성능 개선
- 실행/내보내기 공통 이력 연결

### X밴드 안전성

- 실물 빌드의 상태 조작용 시뮬레이션 명령 차단
- 시리얼 입력 길이 128자 제한
- 성공 반납 상태를 Preferences/NVS에 저장·복원
- `millis()` wraparound와 처리 중 worker/tag 변경 차단 테스트 추가

단, 현재 PC에 PlatformIO/GCC가 없어 변경 후 컴파일·실물 검증은 완료하지 못했다.

## 포트폴리오에서 설명할 핵심

1. 왜 언어를 통일하지 않고 장애 경계를 보존했는가
2. SQLite 로컬 프로필과 PostgreSQL 서버 프로필의 보장 차이는 무엇인가
3. 실행 이력에서 개인정보를 어떻게 최소화했는가
4. 입고 전수 탐색을 어떤 키로 인덱싱했고 기존 매칭 우선순위를 어떻게 보존했는가
5. 검증하지 못한 하드웨어 리스크를 출시 판단에서 어떻게 격리했는가
